from collections.abc import Callable
from urllib.parse import urlparse

from datalyst.config import Settings
from datalyst.connectors.connection import ConnectionSettings
from datalyst.core.exceptions import UnsupportedDataSourceError
from datalyst.core.interfaces import DataSource

# (connection, settings, schemas, learn the SSH host key)
ConnectorFactory = Callable[[ConnectionSettings, Settings, list[str], bool], DataSource]

_factories: dict[str, ConnectorFactory] = {}


def register_connector(*schemes: str) -> Callable[[ConnectorFactory], ConnectorFactory]:
    def decorator(factory: ConnectorFactory) -> ConnectorFactory:
        for scheme in schemes:
            _factories[scheme.lower()] = factory
        return factory

    return decorator


def supported_schemes() -> list[str]:
    return sorted(_factories)


def datasource_kind(url: str) -> str:
    scheme = urlparse(url).scheme.lower().split("+")[0]
    if scheme not in _factories:
        raise UnsupportedDataSourceError(
            f"No connector for '{scheme}://'. Supported: {', '.join(supported_schemes())}."
        )
    return scheme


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
        pool_min_size=settings.query_pool_min_size,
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


@register_connector("files")
def _create_files(
    connection: ConnectionSettings,
    settings: Settings,
    include_schemas: list[str],
    learn_ssh_host_key: bool,
) -> DataSource:
    from pathlib import Path

    from datalyst.connectors.files import FilesDataSource

    return FilesDataSource(
        connection.url,
        Path(settings.files_dir),
        timeout_seconds=settings.query_timeout_seconds,
        max_rows=settings.query_max_rows,
    )
