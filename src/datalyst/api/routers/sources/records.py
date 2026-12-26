from fastapi import APIRouter

from datalyst.api.audit import about_source, differences, record
from datalyst.api.deps import Admin, AppServices, CurrentUser, Services
from datalyst.api.routers.files import delete_files
from datalyst.api.routers.sources.connection_check import (
    connection_at,
    database_kind,
    merged_connection,
    try_connection,
)
from datalyst.api.schemas import SourceCreate, SourceUpdate
from datalyst.connectors import UPLOAD_KINDS, canonical_kind, datasource_kind
from datalyst.core.connection import ConnectionSettings
from datalyst.core.exceptions import ConfigurationError
from datalyst.core.models import DataSourceInfo
from datalyst.core.names import chosen_name

router = APIRouter(prefix="/api/sources", tags=["sources"])

SOURCE_FIELDS = {
    "include_schemas": "schemas",
    "llm_data_policy": "what the AI model sees",
    "sync_interval_seconds": "seconds between checks",
}


@router.get("")
def list_sources(user: CurrentUser, app: Services) -> list[DataSourceInfo]:
    return [source for source in app.metastore.sources.all() if user.can_use(source.id)]


@router.post("", status_code=201)
def create_source(body: SourceCreate, admin: Admin, app: Services) -> DataSourceInfo:
    sent = {"url": body.url} if body.connection is None else body.connection
    connection = merged_connection(sent, None)
    name = chosen_name(body.name)
    kind = database_kind(connection)
    connection = try_connection(app, connection, body.include_schemas)
    source = app.metastore.sources.create(
        name,
        kind,
        connection,
        include_schemas=body.include_schemas,
        llm_data_policy=body.llm_data_policy,
        sync_interval_seconds=body.sync_interval_seconds,
        open_to_all=body.open_to_all,
    )
    record(app, admin.user, "Added a source", source.name, about_source(source))
    return source


@router.get("/{source_id}")
def get_source(source_id: int, user: CurrentUser, app: Services) -> DataSourceInfo:
    user.require_source(source_id)
    return app.metastore.sources.get(source_id)


@router.patch("/{source_id}")
def update_source(
    source_id: int, body: SourceUpdate, admin: Admin, app: Services
) -> DataSourceInfo:
    sources = app.metastore.sources
    current = sources.get(source_id)
    if current.kind in UPLOAD_KINDS and (body.url or body.connection):
        raise ConfigurationError("Files have no connection to change.")
    if body.url is not None and body.connection is not None:
        raise ConfigurationError("Send either url or connection, not both.")
    connection = _changed_connection(app, source_id, body)
    if connection is not None:
        _refuse_other_kind(connection, current.kind)
        include_schemas = body.include_schemas or current.include_schemas
        connection = try_connection(app, connection, include_schemas)
        sources.set_connection(source_id, connection)
    elif body.include_schemas and body.include_schemas != current.include_schemas:
        try_connection(app, sources.connection(source_id), body.include_schemas)
    # Like a field left out, null changes nothing.
    fields = body.model_dump(exclude_none=True, exclude={"url", "connection"})
    updated = sources.update(source_id, **fields)
    changes = "connection; " if connection is not None else ""
    changes += differences(current, updated, SOURCE_FIELDS)
    if changes:
        record(app, admin.user, "Changed a source", current.name, changes.rstrip("; "))
    app.registry.forget(source_id)
    sources.request_check(source_id)
    return updated


def _changed_connection(
    app: AppServices, source_id: int, body: SourceUpdate
) -> ConnectionSettings | None:
    """What the source will connect with, or None if that stays as it is."""
    if body.connection is None and body.url is None:
        return None
    stored = app.metastore.sources.connection(source_id)
    if body.connection is not None:
        return merged_connection(body.connection, stored)
    return connection_at(body.url, stored)


def _refuse_other_kind(connection: ConnectionSettings, current_kind: str) -> None:
    if datasource_kind(connection.url) != canonical_kind(current_kind):
        raise ConfigurationError(
            f"This source is a {current_kind} database; add a new source for "
            "a different kind."
        )


@router.delete("/{source_id}", status_code=204)
def delete_source(source_id: int, user: CurrentUser, app: Services) -> None:
    source = app.metastore.sources.get(source_id)
    user.require_owner(source.owner_id)
    app.registry.forget(source_id)
    delete_files(app, source_id)
    app.metastore.sources.delete(source_id)
    record(app, user.user, "Deleted a source", source.name)
