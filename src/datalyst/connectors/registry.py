from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from datalyst.config import Settings, get_boot_settings
from datalyst.core.connection import ConnectionSettings
from datalyst.core.exceptions import UnsupportedDataSourceError
from datalyst.core.interfaces import DataSource


@dataclass(frozen=True)
class ConnectorRequest:
    """What a data source is made from."""

    connection: ConnectionSettings
    settings: Settings
    include_schemas: list[str]
    learn_ssh_host_key: bool

    def limits(self) -> dict[str, Any]:
        return {
            "timeout_seconds": self.settings.query_timeout_seconds,
            "max_rows": self.settings.query_max_rows,
        }

    def server_options(self) -> dict[str, Any]:
        """What the connectors of all database servers take."""
        return {
            **self.limits(),
            "include_schemas": self.include_schemas,
            "pool_max_size": self.settings.query_pool_max_size,
            "learn_ssh_host_key": self.learn_ssh_host_key,
        }


ConnectorFactory = Callable[[ConnectorRequest], DataSource]

_factories: dict[str, ConnectorFactory] = {}
# Every accepted scheme to the source kind it is saved as (its first scheme).
_kinds: dict[str, str] = {}
# Sources kept as files here: uploads, fetched sheets and buckets. Their address names
# a folder of ours, so it is never accepted from outside.
UPLOAD_KINDS = ("files", "sqlite-upload", "google-sheets", "s3")


def register_connector(*schemes: str) -> Callable[[ConnectorFactory], ConnectorFactory]:
    def decorator(factory: ConnectorFactory) -> ConnectorFactory:
        for scheme in schemes:
            _factories[scheme.lower()] = factory
            _kinds[scheme.lower()] = schemes[0].lower()
        return factory

    return decorator


def canonical_kind(kind: str) -> str:
    """The same kind for every spelling of a scheme (postgres, postgresql)."""
    return _kinds.get(kind.lower(), kind.lower())


def supported_schemes() -> list[str]:
    return sorted(_factories)


def datasource_kind(url: str) -> str:
    scheme = urlparse(url).scheme.lower().split("+")[0]
    if scheme not in _factories:
        raise UnsupportedDataSourceError(
            (
                f"Datalyst can't connect to '{scheme}://' addresses."
                if scheme
                else "This is not a database address."
            )
            + " Use one that starts with postgresql://, mysql://, sqlserver://, "
            "oracle://, clickhouse:// or mongodb://."
        )
    return _kinds[scheme]


def create_datasource(
    connection: ConnectionSettings | str,
    settings: Settings,
    include_schemas: list[str] | None = None,
    *,
    learn_ssh_host_key: bool = False,
) -> DataSource:
    """A data source for the connection. ``learn_ssh_host_key`` lets a first
    connection test accept and report an SSH server's key (see tunnel.py)."""
    if isinstance(connection, str):
        connection = ConnectionSettings(url=connection)
    create = _factories[datasource_kind(connection.url)]
    return create(
        ConnectorRequest(
            connection, settings, include_schemas or [], learn_ssh_host_key
        )
    )


@register_connector("postgresql", "postgres")
def _create_postgres(request: ConnectorRequest) -> DataSource:
    from datalyst.connectors.postgres import PostgresDataSource

    settings = request.settings
    return PostgresDataSource(
        request.connection,
        **request.server_options(),
        sample_values=settings.query_sample_values,
        # The environment can still set these the wrong way round.
        pool_min_size=min(settings.query_pool_min_size, settings.query_pool_max_size),
    )


@register_connector("mysql")
def _create_mysql(request: ConnectorRequest) -> DataSource:
    from datalyst.connectors.mysql import MySQLDataSource

    return MySQLDataSource(request.connection, **request.server_options())


@register_connector("sqlserver", "mssql")
def _create_sqlserver(request: ConnectorRequest) -> DataSource:
    from datalyst.connectors.sqlserver import SqlServerDataSource

    return SqlServerDataSource(request.connection, **request.server_options())


@register_connector("oracle")
def _create_oracle(request: ConnectorRequest) -> DataSource:
    from datalyst.connectors.oracle import OracleDataSource

    return OracleDataSource(request.connection, **request.server_options())


@register_connector("clickhouse", "clickhousedb")
def _create_clickhouse(request: ConnectorRequest) -> DataSource:
    from datalyst.connectors.clickhouse import ClickHouseDataSource

    return ClickHouseDataSource(request.connection, **request.server_options())


@register_connector("mongodb")
def _create_mongodb(request: ConnectorRequest) -> DataSource:
    from datalyst.connectors.mongodb import MongoDataSource

    return MongoDataSource(request.connection, **request.server_options())


@register_connector("files")
@register_connector("google-sheets")
@register_connector("s3")
def _create_files(request: ConnectorRequest) -> DataSource:
    from datalyst.connectors.files import LockedFilesDataSource

    return LockedFilesDataSource(
        request.connection.url, Path(request.settings.files_dir), **request.limits()
    )


@register_connector("sqlite")
def _create_sqlite(request: ConnectorRequest) -> DataSource:
    from datalyst.connectors.sqlite import LockedSQLiteDataSource, allowed_file

    path = allowed_file(request.connection.url, get_boot_settings().sqlite_dir)
    return LockedSQLiteDataSource(path, **request.limits())


@register_connector("sqlite-upload")
def _create_uploaded_sqlite(request: ConnectorRequest) -> DataSource:
    from datalyst.connectors.sqlite import LockedSQLiteDataSource, SQLiteStore

    folder = Path(request.settings.files_dir).expanduser()
    store = SQLiteStore.from_url(folder, request.connection.url)
    return LockedSQLiteDataSource(store.path, unchanging=True, **request.limits())
