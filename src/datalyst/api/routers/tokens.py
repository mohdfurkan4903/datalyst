from typing import Annotated

from fastapi import APIRouter, Path
from pydantic import BaseModel, Field

from datalyst.api.audit import owner, record
from datalyst.api.deps import CurrentUser, Services
from datalyst.api.schemas import ExactFields
from datalyst.core.exceptions import NotFoundError
from datalyst.core.models import AccessToken

router = APIRouter(prefix="/api/tokens", tags=["access tokens"])


class TokenCreate(ExactFields):
    name: str = Field(min_length=1, max_length=100)
    days: int = Field(default=90, ge=1, le=3650)


class CreatedToken(BaseModel):
    token: AccessToken
    secret: str


@router.get("")
def list_tokens(
    user: CurrentUser, app: Services, everyone: bool = False
) -> list[AccessToken]:
    """The caller's access tokens; everyone's for admins who ask."""
    if everyone:
        user.require_admin()
    return app.metastore.tokens.list(None if everyone else user.user.id)


@router.post("", status_code=201)
def create_token(body: TokenCreate, user: CurrentUser, app: Services) -> CreatedToken:
    """A token for an AI tool to connect over MCP as the caller. The secret is
    in this response only: Datalyst keeps just its hash."""
    token, secret = app.auth.create_access_token(
        user.user,
        body.name,
        body.days,
        app.config.current().mcp_token_max_days,
    )
    record(app, user.user, "Made an access token", token.name, f"for {body.days} days")
    return CreatedToken(token=token, secret=secret)


@router.delete("/{token_id}", status_code=204)
def delete_token(
    token_id: Annotated[int, Path(ge=1)], user: CurrentUser, app: Services
) -> None:
    """Revoke a token at once. Users revoke their own; admins anyone's."""
    token = app.metastore.tokens.get(token_id)
    if token.user_id != user.user.id and not user.is_admin:
        raise NotFoundError(f"Access token {token_id} does not exist.")
    app.metastore.tokens.delete(token_id)
    record(
        app, user.user, "Revoked an access token", token.name, owner(app, token.user_id)
    )
