from typing import Annotated, Any

from fastapi import APIRouter, Path
from pydantic import BaseModel

from datalyst.api.audit import owner, record
from datalyst.api.deps import CurrentUser, Services
from datalyst.core.exceptions import NotFoundError
from datalyst.core.models import AppConnection
from datalyst.services.oauth import describe_redirect

router = APIRouter(tags=["OAuth"])


class ConnectedApp(BaseModel):
    id: int
    name: str
    returns_to: str
    user_email: str | None

    created_at: Any
    expires_at: Any
    last_used_at: Any = None


@router.get("/api/connections")
def list_connections(
    user: CurrentUser, app: Services, everyone: bool = False
) -> list[ConnectedApp]:
    """The apps the caller connected by signing in; everyone's for admins who ask."""
    if everyone:
        user.require_admin()
    connections = app.metastore.oauth.connections(None if everyone else user.user.id)
    return [_connected_app(connection) for connection in connections]


def _connected_app(connection: AppConnection) -> ConnectedApp:
    return ConnectedApp(
        id=connection.id,
        name=connection.app_name,
        returns_to=_returns_to(connection),
        user_email=connection.user_email,
        created_at=connection.created_at,
        expires_at=connection.expires_at,
        last_used_at=connection.last_used_at,
    )


def _returns_to(connection: AppConnection) -> str:
    """Where it sent the person, or all it could have for a connection from before that
    was kept."""
    known = connection.redirect_uri
    addresses = [known] if known else connection.redirect_uris
    return " or ".join(dict.fromkeys(map(describe_redirect, addresses)))


@router.delete("/api/connections/{connection_id}", status_code=204)
def disconnect(
    connection_id: Annotated[int, Path(ge=1)], user: CurrentUser, app: Services
) -> None:
    """Disconnect an app at once. Users disconnect their own; admins anyone's."""
    connection = app.metastore.oauth.connection(connection_id)
    if connection.user_id != user.user.id and not user.is_admin:
        raise NotFoundError(f"Connected app {connection_id} does not exist.")
    app.metastore.oauth.disconnect(connection_id)
    whose = owner(app, connection.user_id)
    record(app, user.user, "Disconnected an app", connection.app_name, whose)
