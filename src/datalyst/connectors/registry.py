from collections.abc import Callable
from urllib.parse import urlparse

from datalyst.config import Settings, get_boot_settings
from datalyst.connectors.connection import ConnectionSettings
from datalyst.core.exceptions import UnsupportedDataSourceError
from datalyst.core.interfaces import DataSource

# (connection, settings, schemas, learn the SSH host key)
ConnectorFactory = Callable[[ConnectionSettings, Settings, list[str], bool], DataSource]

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
    return _factories[datasource_kind(connection.url)](
        connection, settings, include_schemas or [], learn_ssh_host_key
    )


@register_connector("postgresql", "postgres")
def _create_postgres(
    connection: ConnectionSettings,
    settings: Settings,
    include_schemas: list[str],
    learn_ssh_host_key: bool,
) -> DataSource:
    from datalyst.connectors.postgres import PostgresDataSource

    return PostgresDataSource(
        connection,
        timeout_seconds=settings.query_timeout_seconds,
        max_rows=settings.query_max_rows,
        include_schemas=include_schemas,
        sample_values=settings.query_sample_values,
        # The environment can still set these the wrong way round.
        pool_min_size=min(settings.query_pool_min_size, settings.query_pool_max_size),
        pool_max_size=settings.query_pool_max_size,
        learn_ssh_host_key=learn_ssh_host_key,
    )


@register_connector("mysql")
def _create_mysql(
    connection: ConnectionSettings,
    settings: Settings,
    include_schemas: list[str],
    learn_ssh_host_key: bool,
) -> DataSource:
    from datalyst.connectors.mysql import MySQLDataSource

    return MySQLDataSource(
        connection,
        timeout_seconds=settings.query_timeout_seconds,
        max_rows=settings.query_max_rows,
        include_schemas=include_schemas,
        pool_max_size=settings.query_pool_max_size,
        learn_ssh_host_key=learn_ssh_host_key,
    )


@register_connector("sqlserver", "mssql")
def _create_sqlserver(
    connection: ConnectionSettings,
    settings: Settings,
    include_schemas: list[str],
    learn_ssh_host_key: bool,
) -> DataSource:
    from datalyst.connectors.sqlserver import SqlServerDataSource

    return SqlServerDataSource(
        connection,
        timeout_seconds=settings.query_timeout_seconds,
        max_rows=settings.query_max_rows,
        include_schemas=include_schemas,
        pool_max_size=settings.query_pool_max_size,
        learn_ssh_host_key=learn_ssh_host_key,
    )


@register_connector("oracle")
def _create_oracle(
    connection: ConnectionSettings,
    settings: Settings,
    include_schemas: list[str],
    learn_ssh_host_key: bool,
) -> DataSource:
    from datalyst.connectors.oracle import OracleDataSource

    return OracleDataSource(
        connection,
        timeout_seconds=settings.query_timeout_seconds,
        max_rows=settings.query_max_rows,
        include_schemas=include_schemas,
        pool_max_size=settings.query_pool_max_size,
        learn_ssh_host_key=learn_ssh_host_key,
    )


@register_connector("clickhouse", "clickhousedb")
def _create_clickhouse(
    connection: ConnectionSettings,
    settings: Settings,
    include_schemas: list[str],
    learn_ssh_host_key: bool,
) -> DataSource:
    from datalyst.connectors.clickhouse import ClickHouseDataSource

    return ClickHouseDataSource(
        connection,
        timeout_seconds=settings.query_timeout_seconds,
        max_rows=settings.query_max_rows,
        include_schemas=include_schemas,
        pool_max_size=settings.query_pool_max_size,
        learn_ssh_host_key=learn_ssh_host_key,
    )


@register_connector("mongodb")
def _create_mongodb(
    connection: ConnectionSettings,
    settings: Settings,
    include_schemas: list[str],
    learn_ssh_host_key: bool,
) -> DataSource:
    from datalyst.connectors.mongodb import MongoDataSource

    return MongoDataSource(
        connection,
        timeout_seconds=settings.query_timeout_seconds,
        max_rows=settings.query_max_rows,
        include_schemas=include_schemas,
        pool_max_size=settings.query_pool_max_size,
        learn_ssh_host_key=learn_ssh_host_key,
    )


@register_connector("files")
@register_connector("google-sheets")
@register_connector("s3")
def _create_files(
    connection: ConnectionSettings,
    settings: Settings,
    include_schemas: list[str],
    learn_ssh_host_key: bool,
) -> DataSource:
    from pathlib import Path

    from datalyst.connectors.files import LockedFilesDataSource

    return LockedFilesDataSource(
        connection.url,
        Path(settings.files_dir),
        timeout_seconds=settings.query_timeout_seconds,
        max_rows=settings.query_max_rows,
    )


@register_connector("sqlite")
def _create_sqlite(
    connection: ConnectionSettings,
    settings: Settings,
    include_schemas: list[str],
    learn_ssh_host_key: bool,
) -> DataSource:
    from datalyst.connectors.sqlite import LockedSQLiteDataSource, allowed_file

    return LockedSQLiteDataSource(
        allowed_file(connection.url, get_boot_settings().sqlite_dir),
        timeout_seconds=settings.query_timeout_seconds,
        max_rows=settings.query_max_rows,
    )


@register_connector("sqlite-upload")
def _create_uploaded_sqlite(
    connection: ConnectionSettings,
    settings: Settings,
    include_schemas: list[str],
    learn_ssh_host_key: bool,
) -> DataSource:
    from pathlib import Path

    from datalyst.connectors.sqlite import LockedSQLiteDataSource, SQLiteStore

    store = SQLiteStore.from_url(Path(settings.files_dir).expanduser(), connection.url)
    return LockedSQLiteDataSource(
        store.path,
        unchanging=True,
        timeout_seconds=settings.query_timeout_seconds,
        max_rows=settings.query_max_rows,
    )
