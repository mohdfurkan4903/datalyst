"""Checks of a connection an admin typed in, before it is saved."""

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from pydantic import ValidationError

from datalyst.api.deps import AppServices
from datalyst.connectors import UPLOAD_KINDS, create_datasource, datasource_kind
from datalyst.core.connection import ConnectionSettings, check_address, merge_secrets
from datalyst.core.exceptions import ConfigurationError, QueryExecutionError, brief
from datalyst.core.interfaces import CatalogIntrospector
from datalyst.core.invalid_values import reason

# Tables that together mark a Datalyst metastore.
METASTORE_TABLES = frozenset({"instance", "users", "settings", "sync_jobs"})


def merged_connection(
    edit: dict[str, Any], stored: ConnectionSettings | None
) -> ConnectionSettings:
    with _invalid_settings_refused():
        return merge_secrets(edit, stored)


def connection_at(url: str, stored: ConnectionSettings) -> ConnectionSettings:
    """The stored connection with another address."""
    with _invalid_settings_refused():
        check_address(url)
        return ConnectionSettings.model_validate({**stored.model_dump(), "url": url})


@contextmanager
def _invalid_settings_refused() -> Iterator[None]:
    try:
        yield
    except ValidationError as e:
        problems = "; ".join(
            ": ".join([*map(str, error["loc"][-1:]), reason(error)])
            for error in e.errors()
        )
        raise ConfigurationError(f"Invalid connection settings: {problems}") from e
    except ValueError as e:
        raise ConfigurationError(str(e)) from e


def database_kind(connection: ConnectionSettings) -> str:
    """The kind of a database someone typed in. Uploads have an address too, but
    it names a folder of ours: accepting it would open another user's files."""
    kind = datasource_kind(connection.url)
    if kind in UPLOAD_KINDS:
        raise ConfigurationError(
            "This address can't be used. Upload a file, or add a Google Sheet."
        )
    return kind


def try_connection(
    app: AppServices, connection: ConnectionSettings, include_schemas: list[str]
) -> ConnectionSettings:
    """Connect once, refusing what can't work. Returns the connection with the
    SSH server's host key filled in when this was the first time it was seen."""
    try:
        with create_datasource(
            connection, app.config.current(), include_schemas, learn_ssh_host_key=True
        ) as datasource:
            datasource.check()
            if isinstance(datasource, CatalogIntrospector):
                tables_by_schema = _tables_by_schema(datasource)
                _refuse_schemas_without_tables(tables_by_schema, include_schemas)
                _refuse_metastore(tables_by_schema)
            learned_host_key = getattr(datasource, "learned_ssh_host_key", None)
    except QueryExecutionError as e:
        raise ConfigurationError(
            f"Could not connect to the database: {brief(e)}"
        ) from e
    return _with_host_key(connection, learned_host_key)


def _with_host_key(
    connection: ConnectionSettings, learned_host_key: str | None
) -> ConnectionSettings:
    ssh = connection.ssh
    if not learned_host_key or not ssh or ssh.host_key:
        return connection
    ssh = ssh.model_copy(update={"host_key": learned_host_key})
    return connection.model_copy(update={"ssh": ssh})


def _tables_by_schema(datasource: CatalogIntrospector) -> dict[str, set[str]]:
    """The names of the tables in lower case."""
    tables_by_schema: dict[str, set[str]] = {}
    for fingerprint in datasource.fingerprints():
        table = fingerprint.table
        names = tables_by_schema.setdefault(table.schema_name, set())
        names.add(table.name.lower())
    return tables_by_schema


def _refuse_schemas_without_tables(
    tables_by_schema: dict[str, set[str]], include_schemas: list[str]
) -> None:
    """A misspelt name would look like an empty database."""
    found = {schema.casefold() for schema in tables_by_schema}
    missing = [schema for schema in include_schemas if schema.casefold() not in found]
    if missing:
        names = ", ".join(f"'{schema}'" for schema in missing)
        raise ConfigurationError(
            f"No tables found in the schema {names}. Check the spelling, and that "
            "this login may read it."
        )


def _refuse_metastore(tables_by_schema: dict[str, set[str]]) -> None:
    """Querying Datalyst's own metastore would expose password hashes, API keys
    and the key that signs sign-ins, so that can never be a data source."""
    if any(METASTORE_TABLES <= names for names in tables_by_schema.values()):
        raise ConfigurationError(
            "This database holds a Datalyst metastore (its users and settings), "
            "so it cannot be a data source. Use a database with your own data."
        )
