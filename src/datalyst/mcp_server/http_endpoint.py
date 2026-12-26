import logging
from functools import partial

import anyio
from mcp.server.mcpserver import Context
from starlette.types import ASGIApp, Receive, Scope, Send

from datalyst.core.addresses import MCP_PATH
from datalyst.core.exceptions import AuthenticationError, MetastoreError
from datalyst.mcp_server.address import METADATA_PATH, public_origin
from datalyst.mcp_server.backend import TURNED_OFF, BackendProvider
from datalyst.mcp_server.http_refusal import Refused, send_refusal
from datalyst.mcp_server.tool_caller import http_request
from datalyst.security import Principal
from datalyst.services.oauth import SCOPE, is_app_token
from datalyst.services.public_errors import public_message

logger = logging.getLogger(__name__)

PRINCIPAL_KEY = "datalyst_principal"


class AuthenticatedMcpApp:
    """The MCP endpoint over HTTP: checks the access token on every request
    (so a revoked token or a changed role takes effect at once), then hands
    the request to the MCP transport with the user attached."""

    def __init__(self, transport: ASGIApp, get_backend: BackendProvider) -> None:
        self._transport = transport
        self._get_backend = get_backend

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self._transport(scope, receive, send)
            return
        try:
            principal = await anyio.to_thread.run_sync(
                partial(self._authenticate, bearer_token(scope))
            )
        except Refused as refused:
            logger.info("MCP request refused (%d): %s", refused.status, refused.message)
            challenge = None
            if refused.status == 401:
                challenge = await anyio.to_thread.run_sync(
                    self._challenge, scope, refused
                )
            await send_refusal(send, refused, challenge)
            return
        scope.setdefault("state", {})[PRINCIPAL_KEY] = principal
        await self._transport(scope, receive, send)

    def _authenticate(self, token: str | None) -> Principal:
        try:
            backend = self._get_backend()
            if not backend.config.current().mcp_enabled:
                raise Refused(404, TURNED_OFF)
            if not token:
                raise Refused(
                    401,
                    "Send a Datalyst access token as 'Authorization: Bearer <token>'. "
                    "Create one in Datalyst under Connect AI tools.",
                )
            if is_app_token(token):
                return backend.oauth.authenticate(token)
            return backend.auth.authenticate_access_token(token)
        except AuthenticationError as error:
            raise Refused(401, str(error), token_sent=True) from error
        except MetastoreError as error:
            logger.exception("MCP sign-in failed")
            raise Refused(503, public_message(error)) from error

    def _challenge(self, scope: Scope, refused: Refused) -> str:
        """How to sign in: apps that support OAuth start from here (RFC 9728)."""
        challenge = 'Bearer realm="datalyst"'
        backend = self._get_backend()
        if backend.oauth.enabled:
            origin = public_origin(scope, backend.config.current().mcp_public_url)
            challenge += (
                f', resource_metadata="{origin}{METADATA_PATH}{MCP_PATH}"'
                f', scope="{SCOPE}"'
            )
        if refused.token_sent:
            challenge += ', error="invalid_token"'
        return challenge


def bearer_token(scope: Scope) -> str | None:
    for name, value in scope.get("headers", []):
        if name == b"authorization":
            scheme, _, credentials = value.decode("latin-1").partition(" ")
            if scheme.lower() == "bearer" and credentials.strip():
                return credentials.strip()
            return None
    return None


def request_principal(context: Context) -> Principal:
    """The user the HTTP endpoint authenticated for this request."""
    request = http_request(context)
    principal = request.scope.get("state", {}).get(PRINCIPAL_KEY) if request else None
    if principal is None:
        raise AuthenticationError("Missing access token.")
    return principal
