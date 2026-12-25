from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response

from datalyst.api.deps import Services
from datalyst.api.routers.oauth.answers import server_origin, turned_off
from datalyst.core.addresses import MCP_PATH
from datalyst.mcp_server.address import METADATA_PATH
from datalyst.services.oauth import AUTH_METHODS, SCOPE

router = APIRouter(tags=["OAuth"])

ASK_AGAIN = {"Cache-Control": "no-cache"}


@router.get(METADATA_PATH, include_in_schema=False)
@router.get(METADATA_PATH + MCP_PATH, include_in_schema=False)
def resource_metadata(request: Request, app: Services) -> Response:
    """Tells an app which server signs users in for the MCP endpoint (RFC 9728)."""
    if not app.oauth.enabled:
        return turned_off()
    origin = server_origin(request, app)
    return JSONResponse(
        {
            "resource": origin + MCP_PATH,
            "resource_name": "Datalyst",
            "authorization_servers": [origin],
            "scopes_supported": [SCOPE],
            "bearer_methods_supported": ["header"],
        },
        headers=ASK_AGAIN,
    )


@router.get("/.well-known/oauth-authorization-server", include_in_schema=False)
def server_metadata(request: Request, app: Services) -> Response:
    """The sign-in server's addresses and abilities (RFC 8414)."""
    if not app.oauth.enabled:
        return turned_off()
    origin = server_origin(request, app)
    return JSONResponse(
        {
            "issuer": origin,
            "authorization_endpoint": f"{origin}/oauth/authorize",
            "token_endpoint": f"{origin}/oauth/token",
            "registration_endpoint": f"{origin}/oauth/register",
            "revocation_endpoint": f"{origin}/oauth/revoke",
            "scopes_supported": [SCOPE],
            "response_types_supported": ["code"],
            "response_modes_supported": ["query"],
            "grant_types_supported": ["authorization_code", "refresh_token"],
            "token_endpoint_auth_methods_supported": list(AUTH_METHODS),
            "revocation_endpoint_auth_methods_supported": list(AUTH_METHODS),
            "code_challenge_methods_supported": ["S256"],
            "authorization_response_iss_parameter_supported": True,
        },
        headers=ASK_AGAIN,
    )
