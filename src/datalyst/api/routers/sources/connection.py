from typing import Any

from fastapi import APIRouter

from datalyst.api.deps import Admin, Services
from datalyst.api.routers.sources.connection_check import (
    database_kind,
    merged_connection,
    try_connection,
)
from datalyst.api.schemas import SourceConnectionTest
from datalyst.connectors import canonical_kind
from datalyst.core.connection import ConnectionSettings, describe

router = APIRouter(prefix="/api/sources", tags=["sources"])


@router.get("/{source_id}/connection")
def get_connection(source_id: int, _: Admin, app: Services) -> dict:
    """How the source connects, for the edit form. Passwords, keys and
    certificates are never returned: only whether each one is set."""
    return _described(app.metastore.sources.connection(source_id))


@router.post("/test-connection")
def test_connection(body: SourceConnectionTest, _: Admin, app: Services) -> dict:
    """Try a connection without saving it. When editing a source, secrets left
    out are taken from it."""
    stored = None
    if body.source_id is not None:
        stored = app.metastore.sources.connection(body.source_id)
    connection = merged_connection(body.connection, stored)
    database_kind(connection)
    tried = try_connection(app, connection, body.include_schemas)
    return {"ok": True, "connection": _described(tried)}


def _described(connection: ConnectionSettings) -> dict[str, Any]:
    summary = describe(connection)
    summary["kind"] = canonical_kind(summary["kind"])
    return summary
