"""OAuth endpoints that let AI tools connect by signing the user in.

``/oauth/authorize`` is a page people see: it always asks for the password, so
no other site can approve an app on a signed-in user's behalf, and it needs no
cookies. The rest is called by the apps themselves.
"""

import html
import json
import logging
from collections.abc import Mapping
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Path, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from pydantic import BaseModel

from datalyst.api.deps import CurrentUser, Services
from datalyst.core.addresses import MCP_PATH
from datalyst.core.exceptions import AuthenticationError, NotFoundError
from datalyst.core.models import AppConnection
from datalyst.mcp_server.address import METADATA_PATH, public_origin
from datalyst.services.oauth import (
    AUTH_METHODS,
    SCOPE,
    AuthorizationRequest,
    OAuthError,
    describe_redirect,
    redirect_with,
)

logger = logging.getLogger(__name__)

router = APIRouter(tags=["OAuth"])

PASSED_ON = (
    "client_id",
    "redirect_uri",
    "response_type",
    "state",
    "code_challenge",
    "code_challenge_method",
    "resource",
)
NO_STORE = {"Cache-Control": "no-store", "Pragma": "no-cache"}
PAGE_HEADERS = {
    **NO_STORE,
    "Content-Security-Policy": (
        "default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; "
        "frame-ancestors 'none'"
    ),
    "X-Frame-Options": "DENY",
    "X-Content-Type-Options": "nosniff",
    # Lets the form name its origin, which decide() checks, and nobody else.
    "Referrer-Policy": "same-origin",
}


async def _form(request: Request) -> dict[str, str]:
    # Only the plain form encoding: nothing here takes a file.
    kind = request.headers.get("content-type", "").split(";")[0].strip().lower()
    if kind != "application/x-www-form-urlencoded":
        return {}
    form = await request.form()
    return {name: value for name, value in form.items() if isinstance(value, str)}


async def _json(request: Request) -> Any:
    try:
        return json.loads(await request.body())
    except ValueError:
        return None


Form = Annotated[dict[str, str], Depends(_form)]


# Discovery


@router.get(METADATA_PATH, include_in_schema=False)
@router.get(METADATA_PATH + MCP_PATH, include_in_schema=False)
def resource_metadata(request: Request, app: Services) -> Response:
    """Tells an app which server signs users in for the MCP endpoint (RFC 9728)."""
    if not app.oauth.enabled:
        return _off()
    origin = _origin(request, app)
    return JSONResponse(
        {
            "resource": origin + MCP_PATH,
            "resource_name": "Datalyst",
            "authorization_servers": [origin],
            "scopes_supported": [SCOPE],
            "bearer_methods_supported": ["header"],
        },
        headers={"Cache-Control": "no-cache"},
    )


@router.get("/.well-known/oauth-authorization-server", include_in_schema=False)
def server_metadata(request: Request, app: Services) -> Response:
    """The sign-in server's addresses and abilities (RFC 8414)."""
    if not app.oauth.enabled:
        return _off()
    origin = _origin(request, app)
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
        headers={"Cache-Control": "no-cache"},
    )


# Called by apps


@router.post("/oauth/register", include_in_schema=False)
def register(app: Services, body: Annotated[Any, Depends(_json)]) -> Response:
    if not app.oauth.enabled:
        return _off()
    try:
        if not isinstance(body, dict):
            raise OAuthError("invalid_client_metadata", "Send a JSON object.")
        client, secret = app.oauth.register(body)
    except OAuthError as e:
        return _refusal(e)
    answer: dict[str, Any] = {
        "client_id": client.id,
        "client_name": client.name,
        "redirect_uris": client.redirect_uris,
        "grant_types": ["authorization_code", "refresh_token"],
        "response_types": ["code"],
        "token_endpoint_auth_method": client.auth_method,
        "scope": SCOPE,
    }
    if secret:
        answer |= {"client_secret": secret, "client_secret_expires_at": 0}
    return JSONResponse(answer, 201, headers=NO_STORE)


@router.post("/oauth/token", include_in_schema=False)
def token(request: Request, app: Services, form: Form) -> Response:
    if not app.oauth.enabled:
        return _off()
    try:
        issued = app.oauth.exchange(
            form, request.headers.get("authorization"), _origin(request, app)
        )
    except OAuthError as e:
        return _refusal(e)
    return JSONResponse(issued, headers=NO_STORE)


@router.post("/oauth/revoke", include_in_schema=False)
def revoke(request: Request, app: Services, form: Form) -> Response:
    if not app.oauth.enabled:
        return _off()
    try:
        app.oauth.revoke(form, request.headers.get("authorization"))
    except OAuthError as e:
        return _refusal(e)
    return Response(status_code=200, headers=NO_STORE)


# The page a person sees


@router.get("/oauth/authorize", include_in_schema=False)
def authorize(request: Request, app: Services) -> Response:
    params = dict(request.query_params)
    checked = _check(request, app, params)
    if isinstance(checked, Response):
        return checked
    return _approval_page(checked, params)


@router.post("/oauth/authorize", include_in_schema=False)
def decide(request: Request, app: Services, form: Form) -> Response:
    if not _from_our_page(request, app):
        return _message_page(
            "This request came from another site",
            "Go back to the app and connect it again. If this keeps happening, an "
            "admin should set the site's address in Datalyst under Settings → "
            "Advanced → AI tools.",
            403,
        )
    checked = _check(request, app, form)
    if isinstance(checked, Response):
        return checked
    if form.get("decision") != "allow":
        return _send_back(
            request,
            app,
            checked.redirect_uri,
            checked.state,
            error="access_denied",
            error_description="The user did not approve the app.",
        )
    email = form.get("email", "").strip()
    try:
        code = app.oauth.approve(checked, email, form.get("password", ""))
    except AuthenticationError as e:
        return _approval_page(checked, form, problem=str(e), email=email)
    return _send_back(request, app, checked.redirect_uri, checked.state, code=code)


def _check(
    request: Request, app: Services, params: Mapping[str, str]
) -> AuthorizationRequest | Response:
    """The checked request, or the answer to a bad one. An app or address that
    can't be trusted gets a page here, never a redirect."""
    if not app.oauth.enabled:
        return _message_page(
            "Connecting apps is turned off",
            "An admin can turn it on in Datalyst under Settings → Advanced → AI tools.",
            404,
        )
    try:
        app.oauth.redirect_target(params)
    except OAuthError as e:
        return _message_page("This app can't connect", e.description, 400)
    try:
        return app.oauth.check_request(params, _origin(request, app))
    except OAuthError as e:
        # Not sent back to the app: anyone can register one, so a link here
        # would forward people from this trusted address to any site (RFC 9700).
        return _message_page("This app can't connect", e.description, 400)


def _from_our_page(request: Request, app: Services) -> bool:
    """Whether the approval form was sent from our own page, not by a script on
    another site. Browsers say so themselves; scripts can't change it."""
    site = request.headers.get("sec-fetch-site")
    if site is not None:
        return site == "same-origin"
    origin = request.headers.get("origin")
    return origin is None or origin == _origin(request, app)


def _send_back(
    request: Request, app: Services, uri: str, state: str | None, **answer: str
) -> Response:
    # 303: the browser must not send the form, with the password, along.
    return RedirectResponse(
        redirect_with(uri, **answer, state=state, iss=_origin(request, app)),
        303,
        headers={**NO_STORE, "Referrer-Policy": "no-referrer"},
    )


# Connected apps, for the web app


class ConnectedApp(BaseModel):
    id: int
    name: str
    returns_to: str
    user_email: str | None

    created_at: Any
    expires_at: Any
    last_used_at: Any = None


def _connected(connection: AppConnection) -> ConnectedApp:
    return ConnectedApp(
        id=connection.id,
        name=connection.app_name,
        returns_to=describe_redirect(connection.redirect_uris[0]),
        user_email=connection.user_email,
        created_at=connection.created_at,
        expires_at=connection.expires_at,
        last_used_at=connection.last_used_at,
    )


@router.get("/api/connections")
def list_connections(
    user: CurrentUser, app: Services, everyone: bool = False
) -> list[ConnectedApp]:
    """The apps the caller connected by signing in; everyone's for admins who ask."""
    if everyone:
        user.require_admin()
    found = app.metastore.oauth.connections(None if everyone else user.user.id)
    return [_connected(connection) for connection in found]


@router.delete("/api/connections/{connection_id}", status_code=204)
def disconnect(
    connection_id: Annotated[int, Path(ge=1)], user: CurrentUser, app: Services
) -> None:
    """Disconnect an app at once. Users disconnect their own; admins anyone's."""
    connection = app.metastore.oauth.connection(connection_id)
    if connection.user_id != user.user.id and not user.is_admin:
        raise NotFoundError(f"Connected app {connection_id} does not exist.")
    app.metastore.oauth.disconnect(connection_id)


# Answers


def _origin(request: Request, app: Services) -> str:
    return public_origin(request.scope, app.config.current().mcp_public_url)


def _off() -> Response:
    return JSONResponse(
        {
            "error": "not_found",
            "error_description": "Connecting apps by signing in is turned off.",
        },
        404,
    )


def _refusal(error: OAuthError) -> Response:
    headers = dict(NO_STORE)
    if error.status == 401:
        headers["WWW-Authenticate"] = 'Basic realm="datalyst"'
    return JSONResponse(
        {"error": error.error, "error_description": error.description},
        error.status,
        headers=headers,
    )


STYLE = """
:root { color-scheme: light dark; --line: #8884; --muted: #6b7280; }
* { box-sizing: border-box; }
body { font: 16px/1.5 system-ui, sans-serif; margin: 0; padding: 24px 16px;
  min-height: 100vh; display: grid; place-items: center; }
main { width: 100%; max-width: 420px; border: 1px solid var(--line);
  border-radius: 12px; padding: 28px; }
h1 { font-size: 1.35rem; line-height: 1.3; margin: 0 0 12px; overflow-wrap: anywhere; }
p, ul { margin: 0 0 14px; } ul { padding-left: 20px; }
.muted { color: var(--muted); font-size: .9rem; }
.to { border: 1px solid var(--line); border-radius: 8px; padding: 10px 12px;
  overflow-wrap: anywhere; }
.problem { background: #dc26261f; border-radius: 8px; padding: 10px 12px; }
label { display: block; font-size: .9rem; margin-bottom: 12px; }
input { display: block; width: 100%; font: inherit; padding: 9px 11px; margin-top: 4px;
  border: 1px solid var(--line); border-radius: 8px; }
.buttons { display: flex; gap: 10px; margin-top: 18px; }
button { flex: 1; font: inherit; padding: 10px; border-radius: 8px; cursor: pointer;
  border: 1px solid var(--line); background: transparent; color: inherit; }
button.allow { background: #c0283d; border-color: #c0283d; color: #fff; font-weight: 600; }
"""


def _page(title: str, body: str, status: int = 200) -> HTMLResponse:
    return HTMLResponse(
        '<!doctype html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        f"<title>{html.escape(title)} · Datalyst</title><style>{STYLE}</style></head>"
        f"<body><main>{body}</main></body></html>",
        status,
        headers=PAGE_HEADERS,
    )


def _message_page(title: str, text: str, status: int) -> HTMLResponse:
    body = f"<h1>{html.escape(title)}</h1><p>{html.escape(text)}</p>"
    return _page(title, body, status)


def _approval_page(
    asked: AuthorizationRequest,
    params: Mapping[str, str],
    problem: str = "",
    email: str = "",
) -> HTMLResponse:
    def esc(value: str) -> str:
        return html.escape(value, quote=True)

    name = esc(asked.client.name)
    hidden = "".join(
        f'<input type="hidden" name="{field}" value="{esc(params[field])}">'
        for field in PASSED_ON
        if field in params
    )
    alert = f'<p class="problem" role="alert">{esc(problem)}</p>' if problem else ""
    focus = ("", " autofocus") if email else (" autofocus", "")
    return _page(
        f"Connect {asked.client.name}",
        f"""
<h1>Connect “{name}” to Datalyst?</h1>
<p>It will be able to, as you:</p>
<ul><li>see the data sources you can use, and their tables</li>
<li>ask questions and run read-only queries, and receive the results</li></ul>
<p class="to">You will be sent to <strong>{esc(describe_redirect(asked.redirect_uri))}</strong>.
<span class="muted">Apps choose their own name, so allow this only if you started it
and recognise this address.</span></p>
{alert}
<form method="post" action="/oauth/authorize">{hidden}
<label>Email<input type="email" name="email" value="{esc(email)}" autocomplete="username" required{focus[0]}></label>
<label>Password<input type="password" name="password" autocomplete="current-password" required{focus[1]}></label>
<div class="buttons">
<button class="allow" name="decision" value="allow">Sign in and allow</button>
<button name="decision" value="deny" formnovalidate>Cancel</button></div></form>
<p class="muted" style="margin:16px 0 0">You can disconnect it at any time in Datalyst,
under Connect AI tools.</p>""",
        401 if problem else 200,
    )
