"""What the endpoints that apps call have in common."""

from fastapi import Request
from fastapi.responses import JSONResponse, Response

from datalyst.api.deps import AppServices
from datalyst.mcp_server.address import public_origin
from datalyst.services.oauth import OAuthError

NO_STORE = {"Cache-Control": "no-store", "Pragma": "no-cache"}


def server_origin(request: Request, app: AppServices) -> str:
    return public_origin(request.scope, app.config.current().mcp_public_url)


def turned_off() -> Response:
    return JSONResponse(
        {
            "error": "not_found",
            "error_description": "Connecting apps by signing in is turned off.",
        },
        404,
    )


def refusal(error: OAuthError) -> Response:
    headers = dict(NO_STORE)
    if error.status == 401:
        headers["WWW-Authenticate"] = 'Basic realm="datalyst"'
    return JSONResponse(
        {"error": error.error, "error_description": error.description},
        error.status,
        headers=headers,
    )
