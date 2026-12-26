import hashlib
import threading
from pathlib import Path
from typing import NamedTuple

from datalyst.config import Settings
from datalyst.connectors import create_datasource
from datalyst.connectors.s3 import S3Store
from datalyst.connectors.sheets import SheetsStore
from datalyst.core.connection import ConnectionSettings
from datalyst.core.exceptions import ConfigurationError, NotFoundError
from datalyst.core.interfaces import CatalogIntrospector, DataSource
from datalyst.core.models import DataSourceInfo, SourceStatus
from datalyst.metastore import Metastore


class Refreshed(NamedTuple):
    """The outcome of fetching a copy. Where something went wrong, what was fetched
    before stays."""

    problems: list[str]
    has_more: bool
    # What the source is with these problems: it may be of use without some files.
    status: SourceStatus = SourceStatus.ERROR


class DataSourceProvider:
    """Opens each source once and keeps it open until its connection changes."""

    def __init__(self, settings: Settings, metastore: Metastore) -> None:
        self._settings = settings
        self._metastore = metastore
        self._open: dict[int, tuple[str, DataSource]] = {}
        self._lock = threading.Lock()

    def get(self, source_id: int) -> tuple[DataSourceInfo, DataSource]:
        info = self._metastore.sources.get(source_id)
        connection = self._metastore.sources.connection(source_id)
        identity = _identity(connection, info.include_schemas)
        with self._lock:
            if source_id in self._open:
                open_identity, open_datasource = self._open[source_id]
                if open_identity == identity:
                    return info, open_datasource
                del self._open[source_id]
                open_datasource.close()
            datasource = create_datasource(
                connection, self._settings, info.include_schemas
            )
            self._open[source_id] = (identity, datasource)
        return info, datasource

    def introspector(self, source_id: int) -> CatalogIntrospector:
        _, datasource = self.get(source_id)
        if not isinstance(datasource, CatalogIntrospector):
            raise ConfigurationError(
                f"The {type(datasource).__name__} connector cannot be synced."
            )
        return datasource

    def refresh(self, source_id: int) -> Refreshed:
        """Fetches a source again that is a copy of something elsewhere."""
        kind = self._metastore.sources.get(source_id).kind
        if kind not in (SheetsStore.scheme, S3Store.scheme):
            return Refreshed(problems=[], has_more=False)
        connection = self._metastore.sources.connection(source_id)
        if connection.s3:
            return self._refresh_bucket(connection)
        return self._refresh_sheets(connection)

    def _refresh_bucket(self, connection: ConnectionSettings) -> Refreshed:
        try:
            store = S3Store.from_url(self._files_folder, connection.url)
            problems, has_more = store.refresh(connection.s3, self._most_bytes)
        except ConfigurationError as e:
            return Refreshed(problems=[str(e)], has_more=False)
        if has_more:
            return Refreshed(problems, has_more, SourceStatus.SYNCING)
        has_tables = bool(store.state().get("tables"))
        status = SourceStatus.READY if has_tables else SourceStatus.ERROR
        return Refreshed(problems, has_more, status)

    def _refresh_sheets(self, connection: ConnectionSettings) -> Refreshed:
        store = SheetsStore.from_url(self._files_folder, connection.url)
        problems = store.refresh(connection, self._most_bytes)
        return Refreshed(problems, has_more=False)

    @property
    def _files_folder(self) -> Path:
        return Path(self._settings.files_dir).expanduser()

    @property
    def _most_bytes(self) -> int:
        return self._settings.files_max_upload_mb * 1024**2

    def close_unused(self) -> None:
        """Those of deleted sources, and those whose connection has changed since."""
        with self._lock:
            for source_id, (identity, datasource) in list(self._open.items()):
                if self._identity_now(source_id) != identity:
                    del self._open[source_id]
                    datasource.close()

    def _identity_now(self, source_id: int) -> str | None:
        try:
            info = self._metastore.sources.get(source_id)
            connection = self._metastore.sources.connection(source_id)
        except NotFoundError:
            return None
        return _identity(connection, info.include_schemas)

    def close(self) -> None:
        with self._lock:
            for _, datasource in self._open.values():
                datasource.close()
            self._open.clear()


def _identity(connection: ConnectionSettings, include_schemas: list[str]) -> str:
    """Another one after any change to the connection: address, TLS or tunnel."""
    text = f"{connection.model_dump_json()}|{','.join(include_schemas)}"
    return hashlib.sha256(text.encode()).hexdigest()
