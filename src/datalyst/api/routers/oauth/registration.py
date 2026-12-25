import json
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse, Response

from datalyst.api.deps import Services
from datalyst.api.routers.oauth.answers import NO_STORE, refusal, turned_off
from datalyst.services.oauth import SCOPE, OAuthError

router = APIRouter(tags=["OAuth"])


async def _json(request: Request) -> Any:
    """None if the body is not JSON."""
    try:
        return json.loads(await request.body())
    except ValueError:
        return None


@router.post("/oauth/register", include_in_schema=False)
def register(app: Services, metadata: Annotated[Any, Depends(_json)]) -> Response:
    if not app.oauth.enabled:
        return turned_off()
    try:
        if not isinstance(metadata, dict):
            raise OAuthError("invalid_client_metadata", "Send a JSON object.")
        client, secret = app.oauth.register(metadata)
    except OAuthError as e:
        return refusal(e)
    registered: dict[str, Any] = {
        "client_id": client.id,
        "client_name": client.name,
        "redirect_uris": client.redirect_uris,
        "grant_types": ["authorization_code", "refresh_token"],
        "response_types": ["code"],
        "token_endpoint_auth_method": client.auth_method,
        "scope": SCOPE,
    }
    if secret:
        never = 0
        registered |= {"client_secret": secret, "client_secret_expires_at": never}
    return JSONResponse(registered, 201, headers=NO_STORE)
