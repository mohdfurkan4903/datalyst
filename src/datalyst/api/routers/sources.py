from collections import defaultdict

from fastapi import APIRouter
from pydantic import ValidationError

from datalyst.api.deps import Admin, CurrentUser, Services
from datalyst.api.routers.files import delete_files
from datalyst.api.schemas import (
    SourceAccess,
    SourceConnectionTest,
    SourceCreate,
    SourceUpdate,
)
from datalyst.connectors import (
    UPLOAD_KINDS,
    canonical_kind,
    create_datasource,
    datasource_kind,
)
from datalyst.connectors.connection import ConnectionSettings, describe, merge_secrets
from datalyst.core.exceptions import ConfigurationError, QueryExecutionError, brief
from datalyst.core.interfaces import CatalogIntrospector
from datalyst.core.models import DataSourceInfo
from datalyst.core.names import chosen_name
from datalyst.sync import check_source_request, describe_source_request

router = APIRouter(prefix="/api/sources", tags=["sources"])


@router.get("")
def list_sources(user: CurrentUser, app: Services) -> list[DataSourceInfo]:
    return [s for s in app.metastore.sources.all() if user.can_use(s.id)]


@router.post("", status_code=201)
def create_source(body: SourceCreate, _: Admin, app: Services) -> DataSourceInfo:
    connection = _merged(
        body.connection if body.connection is not None else {"url": body.url}, None
    )
    name = chosen_name(body.name)
    kind = _database_kind(connection)
    connection = _test_connection(app, connection, body.include_schemas)
    return app.metastore.sources.create(
        name,
        kind,
        connection,
        include_schemas=body.include_schemas,
        llm_data_policy=body.llm_data_policy,
        sync_interval_seconds=body.sync_interval_seconds,
    )


@router.get("/{source_id}")
def get_source(source_id: int, user: CurrentUser, app: Services) -> DataSourceInfo:
    user.require_source(source_id)
    return app.metastore.sources.get(source_id)


@router.patch("/{source_id}")
def update_source(
    source_id: int, body: SourceUpdate, _: Admin, app: Services
) -> DataSourceInfo:
    current = app.metastore.sources.get(source_id)
    if current.kind in UPLOAD_KINDS and (body.url or body.connection):
        raise ConfigurationError("Files have no connection to change.")
    if body.url is not None and body.connection is not None:
        raise ConfigurationError("Send either url or connection, not both.")
    new = None
    if body.connection is not None:
        new = _merged(body.connection, app.metastore.sources.connection(source_id))
    elif body.url is not None:
        new = app.metastore.sources.connection(source_id).model_copy(
            update={"url": body.url}
        )
        new = ConnectionSettings.model_validate(new.model_dump())
    if new is not None:
        if datasource_kind(new.url) != canonical_kind(current.kind):
            raise ConfigurationError(
                f"This source is a {current.kind} database; add a new source for "
                "a different kind."
            )
        new = _test_connection(
            app, new, body.include_schemas or current.include_schemas
        )
        app.metastore.sources.set_connection(source_id, new)
    elif body.include_schemas and body.include_schemas != current.include_schemas:
        _test_connection(
            app, app.metastore.sources.connection(source_id), body.include_schemas
        )
    fields = body.model_dump(exclude_unset=True, exclude={"url", "connection"})
    updated = app.metastore.sources.update(source_id, **fields)
    app.registry.forget(source_id)
    app.metastore.sources.request_check(source_id)
    return updated


@router.get("/{source_id}/connection")
def get_connection(source_id: int, _: Admin, app: Services) -> dict:
    """How the source connects, for the edit form. Passwords, keys and
    certificates are never returned: only whether each one is set."""
    return _described(app.metastore.sources.connection(source_id))


@router.post("/test-connection")
def test_connection(body: SourceConnectionTest, _: Admin, app: Services) -> dict:
    """Try a connection without saving it. When editing a source, secrets left
    out are taken from it."""
    old = (
        app.metastore.sources.connection(body.source_id)
        if body.source_id is not None
        else None
    )
    connection = _merged(body.connection, old)
    _database_kind(connection)
    tested = _test_connection(app, connection, body.include_schemas)
    return {"ok": True, "connection": _described(tested)}


@router.delete("/{source_id}", status_code=204)
def delete_source(source_id: int, user: CurrentUser, app: Services) -> None:
    user.require_owner(app.metastore.sources.get(source_id).owner_id)
    app.registry.forget(source_id)
    delete_files(app, source_id)
    app.metastore.sources.delete(source_id)


@router.get("/{source_id}/access")
def get_access(source_id: int, _: Admin, app: Services) -> SourceAccess:
    open_to_all, user_ids = app.metastore.sources.access(source_id)
    return SourceAccess(open_to_all=open_to_all, user_ids=user_ids)


@router.put("/{source_id}/access")
def set_access(
    source_id: int, body: SourceAccess, _: Admin, app: Services
) -> SourceAccess:
    """Let every user use the source, or only the users listed."""
    app.metastore.sources.set_access(source_id, body.open_to_all, body.user_ids)
    return get_access(source_id, _, app)


@router.post("/{source_id}/sync", status_code=202)
def sync_source(source_id: int, _: Admin, app: Services) -> dict:
    app.metastore.sources.get(source_id)
    queued = app.metastore.jobs.enqueue(check_source_request(source_id))
    return {"queued": queued is not None}


@router.post("/{source_id}/describe", status_code=202)
def describe_source(
    source_id: int, _: Admin, app: Services, force: bool = False
) -> dict:
    app.metastore.sources.get(source_id)
    if force:
        app.metastore.catalog.clear_description_keys(source_id)
    queued = app.metastore.jobs.enqueue(describe_source_request(source_id))
    return {"queued": queued is not None}


@router.get("/{source_id}/status")
def source_status(source_id: int, _: Admin, app: Services) -> dict:
    return {
        "source": app.metastore.sources.get(source_id),
        "jobs": app.metastore.jobs.counts(source_id),
        "recent_jobs": app.metastore.jobs.recent(source_id, 20),
        "recent_changes": app.metastore.catalog.recent_changes(source_id, 20),
        "workers": app.metastore.jobs.workers(),
    }


# Tables that together mark a Datalyst metastore.
METASTORE_TABLES = frozenset({"instance", "users", "settings", "sync_jobs"})


def _database_kind(connection: ConnectionSettings) -> str:
    """The kind of a database someone typed in. Uploads have an address too, but
    it names a folder of ours: accepting it would open another user's files."""
    kind = datasource_kind(connection.url)
    if kind in UPLOAD_KINDS:
        raise ConfigurationError(
            "This address can't be used. Upload a file, or add a Google Sheet."
        )
    return kind


def _merged(edit: dict, old: ConnectionSettings | None) -> ConnectionSettings:
    try:
        return merge_secrets(edit, old)
    except ValidationError as e:
        problems = "; ".join(
            str(error["msg"]).removeprefix("Value error, ") for error in e.errors()
        )
        raise ConfigurationError(f"Invalid connection settings: {problems}") from e
    except ValueError as e:
        raise ConfigurationError(str(e)) from e


def _test_connection(
    app, connection: ConnectionSettings, include_schemas: list[str]
) -> ConnectionSettings:
    """Connect once, refusing what can't work. Returns the connection with the
    SSH server's host key filled in when this was the first time it was seen."""
    try:
        with create_datasource(
            connection, app.config.current(), include_schemas, learn_ssh_host_key=True
        ) as datasource:
            datasource.check()
            if isinstance(datasource, CatalogIntrospector):
                _check_tables(datasource, include_schemas)
            learned = getattr(datasource, "learned_ssh_host_key", None)
    except QueryExecutionError as e:
        raise ConfigurationError(
            f"Could not connect to the database: {brief(e)}"
        ) from e
    if learned and connection.ssh and not connection.ssh.host_key:
        ssh = connection.ssh.model_copy(update={"host_key": learned})
        connection = connection.model_copy(update={"ssh": ssh})
    return connection


def _check_tables(datasource: CatalogIntrospector, include_schemas: list[str]) -> None:
    """Refuse schemas that show no tables (a misspelt name would look like an empty
    database), and Datalyst's own metastore.

    Querying Datalyst's own metastore would expose password hashes, API keys
    and the key that signs sign-ins, so that can never be a data source."""
    by_schema: dict[str, set[str]] = defaultdict(set)
    for table in datasource.fingerprints():
        by_schema[table.table.schema_name].add(table.table.name.lower())
    seen = {name.casefold() for name in by_schema}
    if missing := [s for s in include_schemas if s.casefold() not in seen]:
        names = ", ".join(f"'{name}'" for name in missing)
        raise ConfigurationError(
            f"No tables found in the schema {names}. Check the spelling, and that "
            "this login may read it."
        )
    if any(METASTORE_TABLES <= names for names in by_schema.values()):
        raise ConfigurationError(
            "This database holds a Datalyst metastore (its users and settings), "
            "so it cannot be a data source. Use a database with your own data."
        )


def _described(connection: ConnectionSettings) -> dict:
    summary = describe(connection)
    summary["kind"] = canonical_kind(summary["kind"])
    return summary
