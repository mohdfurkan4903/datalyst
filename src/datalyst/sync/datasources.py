import hashlib
import threading
from pathlib import Path

from datalyst.config import Settings
from datalyst.connectors import create_datasource
from datalyst.connectors.s3 import S3Store
from datalyst.connectors.sheets import SheetsStore
from datalyst.core.exceptions import ConfigurationError
from datalyst.core.interfaces import CatalogIntrospector, DataSource
from datalyst.core.models import DataSourceInfo
from datalyst.metastore import Metastore


class DataSourceProvider:
    def __init__(self, settings: Settings, metastore: Metastore) -> None:
        self._settings = settings
        self._metastore = metastore
        self._open: dict[int, tuple[str, DataSource]] = {}
        self._lock = threading.Lock()

    def get(self, source_id: int) -> tuple[DataSourceInfo, DataSource]:
        info = self._metastore.sources.get(source_id)
        connection = self._metastore.sources.connection(source_id)
        # Any change to the connection (address, TLS, tunnel) opens a new one.
        identity = hashlib.sha256(
            f"{connection.model_dump_json()}|{','.join(info.include_schemas)}".encode()
        ).hexdigest()
        with self._lock:
            cached = self._open.get(source_id)
            if cached and cached[0] == identity:
                return info, cached[1]
            if cached:
                cached[1].close()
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

    def refresh(self, source_id: int) -> tuple[list[str], bool]:
        """Fetches a source that is a copy of something elsewhere. Returns what went
        wrong, when what was fetched before stays, and whether there is more to
        fetch."""
        kind = self._metastore.sources.get(source_id).kind
        if kind not in (SheetsStore.scheme, S3Store.scheme):
            return [], False
        connection = self._metastore.sources.connection(source_id)
        root = Path(self._settings.files_dir).expanduser()
        most_bytes = self._settings.files_max_upload_mb * 1024**2
        if connection.s3:
            try:
                store = S3Store.from_url(root, connection.url)
                return store.refresh(connection.s3, most_bytes)
            except ConfigurationError as e:
                return [str(e)], False
        sheets = SheetsStore.from_url(root, connection.url)
        return sheets.refresh(connection, most_bytes), False

    def close(self) -> None:
        with self._lock:
            for _, datasource in self._open.values():
                datasource.close()
            self._open.clear()
