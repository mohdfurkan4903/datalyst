"""OAuth sign-in for AI tools: the authorization server behind the MCP endpoint.

An AI tool registers itself (RFC 7591), sends the user's browser to Datalyst,
and gets a one-time code once the user has signed in and approved it. It
exchanges the code, with the PKCE proof that it started the request, for a
short-lived access token and a refresh token (OAuth 2.1). The tokens open only
the MCP endpoint, acting as that user.
"""

import base64
import hashlib
import hmac
import logging
import re
import secrets
import unicodedata
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import timedelta
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from datalyst.core.addresses import MCP_PATH
from datalyst.core.exceptions import AuthenticationError, NotFoundError
from datalyst.core.models import AppConnection, OAuthClient, OAuthCode, User
from datalyst.metastore import Metastore
from datalyst.metastore.repositories.tokens import token_hash
from datalyst.security import Principal
from datalyst.services.auth import AuthService
from datalyst.services.configuration import ConfigService

logger = logging.getLogger(__name__)

SCOPE = "datalyst"
ACCESS_PREFIX = "dlso_"
REFRESH_PREFIX = "dlsr_"
CODE_LIFETIME = timedelta(minutes=5)
ACCESS_LIFETIME = timedelta(hours=1)
REFRESH_LIFETIME = timedelta(days=30)
REFRESH_GRACE = timedelta(seconds=60)
MAX_UNUSED_CLIENTS = 5000
MAX_REDIRECT_URIS = 10
MAX_URI_LENGTH = 2000
AUTH_METHODS = ("none", "client_secret_post", "client_secret_basic")
LOOPBACK = {"localhost", "127.0.0.1", "::1"}
# Desktop apps that return by their own link scheme. Others must use a scheme
# with a dot, like com.example.app (RFC 8252): short unknown ones include
# system tools that a link can make run commands.
APP_SCHEMES = {
    "claude", "cursor", "goose", "lmstudio", "raycast", "vscode",
    "vscode-insiders", "warp", "windsurf", "zed",
}  # fmt: skip
_CLIENT_ID = re.compile(r"dlsc_[A-Za-z0-9_-]{22}")
_CHALLENGE = re.compile(r"[A-Za-z0-9_-]{43}")
_VERIFIER = re.compile(r"[A-Za-z0-9._~-]{43,128}")
_SCHEME = re.compile(r"[a-z][a-z0-9+.-]*")


class OAuthError(Exception):
    """A refusal, with the error code the OAuth standards name for it."""

    def __init__(self, error: str, description: str, status: int = 400) -> None:
        super().__init__(description)
        self.error = error
        self.description = description
        self.status = status


@dataclass(frozen=True)
class AuthorizationRequest:
    """A checked request by an app to act for a user."""

    client: OAuthClient
    redirect_uri: str
    code_challenge: str
    state: str | None


def is_app_token(token: str) -> bool:
    return token.startswith(ACCESS_PREFIX)


class OAuthService:
    def __init__(
        self, metastore: Metastore, auth: AuthService, config: ConfigService
    ) -> None:
        self._store = metastore.oauth
        self._users = metastore.users
        self._auth = auth
        self._config = config

    @property
    def enabled(self) -> bool:
        settings = self._config.current()
        return settings.mcp_enabled and settings.mcp_oauth_enabled

    def register(self, metadata: Mapping[str, Any]) -> tuple[OAuthClient, str | None]:
        """Register an app from the metadata it sends; returns its secret too,
        unless it is a public app (which PKCE alone protects)."""
        uris = metadata.get("redirect_uris")
        if (
            not isinstance(uris, list)
            or not 1 <= len(uris) <= MAX_REDIRECT_URIS
            or not all(isinstance(uri, str) and _redirect_allowed(uri) for uri in uris)
        ):
            raise OAuthError(
                "invalid_redirect_uri",
                "Send 1 to 10 redirect_uris: https, http to localhost, or an app's "
                "own scheme, without a fragment.",
            )
        method = metadata.get("token_endpoint_auth_method") or "client_secret_basic"
        if method not in AUTH_METHODS:
            raise OAuthError(
                "invalid_client_metadata",
                f"token_endpoint_auth_method must be one of {', '.join(AUTH_METHODS)}.",
            )
        for field, needed in (
            ("grant_types", "authorization_code"),
            ("response_types", "code"),
        ):
            value = metadata.get(field)
            if value is not None and (
                not isinstance(value, list) or needed not in value
            ):
                raise OAuthError(
                    "invalid_client_metadata", f"{field} must include {needed}."
                )
        client = OAuthClient(
            id="dlsc_" + secrets.token_urlsafe(16),
            name=_clean_name(metadata.get("client_name")),
            redirect_uris=uris,
            auth_method=method,
        )
        secret = None if method == "none" else secrets.token_urlsafe(32)
        self._store.add_client(client, secret, MAX_UNUSED_CLIENTS)
        return client, secret

    def redirect_target(self, params: Mapping[str, str]) -> tuple[OAuthClient, str]:
        """The app and the address to send the browser back to. Until both are
        known to belong together, nothing may be sent there."""
        client = self._client(params.get("client_id", ""))
        if client is None:
            raise OAuthError(
                "invalid_client",
                "Datalyst doesn't know this app. Remove Datalyst from the app and "
                "add it again.",
            )
        uri = params.get("redirect_uri")
        if not uri and len(client.redirect_uris) == 1:
            uri = client.redirect_uris[0]
        if not uri or not any(
            _same_redirect(uri, known) for known in client.redirect_uris
        ):
            raise OAuthError(
                "invalid_request",
                "The app asked to return to an address it did not register.",
            )
        return client, uri

    def check_request(
        self, params: Mapping[str, str], issuer: str
    ) -> AuthorizationRequest:
        client, redirect_uri = self.redirect_target(params)
        if params.get("response_type") != "code":
            raise OAuthError(
                "unsupported_response_type", "Only response_type=code is supported."
            )
        challenge = params.get("code_challenge", "")
        if params.get("code_challenge_method") != "S256" or not _CHALLENGE.fullmatch(
            challenge
        ):
            raise OAuthError(
                "invalid_request", "PKCE with code_challenge_method=S256 is required."
            )
        _check_resource(params.get("resource"), issuer)
        return AuthorizationRequest(
            client, redirect_uri, challenge, params.get("state")
        )

    def approve(self, request: AuthorizationRequest, email: str, password: str) -> str:
        """Sign the user in and give the app a one-time code for them."""
        user, _ = self._auth.login(email, password)
        code = secrets.token_urlsafe(32)
        self._store.add_code(
            code,
            OAuthCode(
                client_id=request.client.id,
                user_id=user.id,
                user_version=user.token_version,
                redirect_uri=request.redirect_uri,
                code_challenge=request.code_challenge,
            ),
            CODE_LIFETIME,
        )
        logger.info("User %s connected the app %s", user.id, request.client.id)
        return code

    def exchange(
        self, params: Mapping[str, str], authorization: str | None, issuer: str
    ) -> dict[str, Any]:
        """The token endpoint: a code or a refresh token for new tokens."""
        grant = params.get("grant_type")
        client = self._authenticate_client(params, authorization)
        _check_resource(params.get("resource"), issuer)
        access = ACCESS_PREFIX + secrets.token_urlsafe(32)
        refresh = REFRESH_PREFIX + secrets.token_urlsafe(32)
        if grant == "authorization_code":
            code = params.get("code", "")
            self._check_code(client, code, params)
            issued = self._store.redeem_code(
                code,
                access,
                refresh,
                ACCESS_LIFETIME,
                REFRESH_LIFETIME,
                timedelta(days=self._config.current().mcp_token_max_days),
            )
        elif grant == "refresh_token":
            old = params.get("refresh_token", "")
            connection = self._store.connection_of(old, "refresh")
            if connection is None or connection.client_id != client.id:
                raise _invalid_grant()
            self._current_user(connection)
            issued = self._store.rotate(
                old, access, refresh, ACCESS_LIFETIME, REFRESH_LIFETIME, REFRESH_GRACE
            )
        else:
            raise OAuthError(
                "unsupported_grant_type",
                "Use grant_type authorization_code or refresh_token.",
            )
        if not issued:
            raise _invalid_grant()
        return {
            "access_token": access,
            "token_type": "Bearer",
            "expires_in": int(ACCESS_LIFETIME.total_seconds()),
            "refresh_token": refresh,
            "scope": SCOPE,
        }

    def revoke(self, params: Mapping[str, str], authorization: str | None) -> None:
        """Disconnect the app a token belongs to. An unknown token is fine."""
        client = self._authenticate_client(params, authorization)
        connection = self._store.connection_of(params.get("token", ""))
        if connection is not None and connection.client_id == client.id:
            self._store.disconnect(connection.id)

    def authenticate(self, token: str) -> Principal:
        """The user an app acts for, with their current role and access."""
        connection = (
            self._store.connection_of(token, "access") if self.enabled else None
        )
        if connection is None:
            raise AuthenticationError("The sign-in has expired; connect again.")
        try:
            user = self._current_user(connection)
        except OAuthError as e:
            raise AuthenticationError("The sign-in has ended; connect again.") from e
        self._store.touch(connection.id)
        return self._auth.principal(user)

    def _current_user(self, connection: AppConnection) -> User:
        """The connection's user, unless blocked or given a new password since."""
        try:
            user = self._users.get(connection.user_id)
        except NotFoundError as e:
            raise _invalid_grant() from e
        if not user.active or user.token_version != connection.user_version:
            raise _invalid_grant()
        return user

    def _check_code(
        self, client: OAuthClient, code: str, params: Mapping[str, str]
    ) -> None:
        grant = self._store.code(code)
        if grant is None or grant.client_id != client.id or grant.expired:
            raise _invalid_grant()
        sent_uri = params.get("redirect_uri")
        if sent_uri is not None and sent_uri != grant.redirect_uri:
            raise _invalid_grant()
        verifier = params.get("code_verifier", "")
        if not _VERIFIER.fullmatch(verifier) or not hmac.compare_digest(
            pkce_challenge(verifier), grant.code_challenge
        ):
            raise _invalid_grant()
        try:
            user = self._users.get(grant.user_id)
        except NotFoundError as e:
            raise _invalid_grant() from e
        if not user.active or user.token_version != grant.user_version:
            raise _invalid_grant()

    def _client(self, client_id: str) -> OAuthClient | None:
        # Postgres can't look up text with NUL characters, only fail.
        return (
            self._store.client(client_id) if _CLIENT_ID.fullmatch(client_id) else None
        )

    def _authenticate_client(
        self, params: Mapping[str, str], authorization: str | None
    ) -> OAuthClient:
        client_id, secret = params.get("client_id", ""), params.get("client_secret")
        if authorization and authorization.lower().startswith("basic "):
            client_id, secret = _basic(authorization)
        client = self._client(client_id)
        if client is None:
            raise OAuthError("invalid_client", "Unknown client.", 401)
        # Either way of sending the secret is accepted: apps mix them up.
        if client.secret_hash is not None and not hmac.compare_digest(
            token_hash(secret or ""), client.secret_hash
        ):
            raise OAuthError("invalid_client", "Wrong client secret.", 401)
        return client


def pkce_challenge(verifier: str) -> str:
    digest = hashlib.sha256(verifier.encode()).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode()


def redirect_with(uri: str, **params: str | None) -> str:
    """The app's address with the response added, keeping its own query."""
    parts = urlsplit(uri)
    query = parse_qsl(parts.query, keep_blank_values=True)
    query += [(name, value) for name, value in params.items() if value is not None]
    return urlunsplit(parts._replace(query=urlencode(query)))


def describe_redirect(uri: str) -> str:
    """Where the user is sent next, in words: the one thing about an app that
    it cannot make up."""
    parts = urlsplit(uri)
    if parts.scheme in ("http", "https"):
        if parts.hostname in LOOPBACK:
            return "an app on this computer"
        return parts.netloc
    return f"the app on this device that opens {parts.scheme}: links"


def _invalid_grant() -> OAuthError:
    # One message for every cause, so that it tells a thief nothing.
    return OAuthError(
        "invalid_grant", "The code or token is invalid, expired or already used."
    )


def _check_resource(resource: str | None, issuer: str) -> None:
    """Refuse to issue a token meant for another server (RFC 8707)."""
    if resource and resource.rstrip("/") not in (issuer, issuer + MCP_PATH):
        raise OAuthError(
            "invalid_target", f"This server's address is {issuer}{MCP_PATH}."
        )


def _redirect_allowed(uri: str) -> bool:
    if len(uri) > MAX_URI_LENGTH or not uri.isascii() or not uri.isprintable():
        return False
    if any(c in uri for c in ' "<>\\^`{|}#'):
        return False
    try:
        parts = urlsplit(uri)
        host, _ = parts.hostname, parts.port
    except ValueError:
        return False
    if parts.scheme == "https":
        return bool(host) and "@" not in parts.netloc
    if parts.scheme == "http":
        return host in LOOPBACK and "@" not in parts.netloc
    return parts.scheme in APP_SCHEMES or (
        "." in parts.scheme and bool(_SCHEME.fullmatch(parts.scheme))
    )


def _same_redirect(uri: str, registered: str) -> bool:
    """An exact match, except that an app on the user's own computer may listen
    on any port (RFC 8252)."""
    if uri == registered:
        return True
    if not _redirect_allowed(uri):
        return False
    a, b = urlsplit(uri), urlsplit(registered)
    return (
        a.scheme == b.scheme == "http"
        and a.hostname == b.hostname
        and a.hostname in LOOPBACK
        and (a.path, a.query) == (b.path, b.query)
    )


def _clean_name(name: Any) -> str:
    """An app's name as shown to users, without invisible characters."""
    if not isinstance(name, str):
        return "Unnamed app"
    visible = "".join(
        " " if c.isspace() else c for c in name if c.isspace() or c.isprintable()
    )
    visible = "".join(c for c in visible if unicodedata.category(c)[0] != "C")
    return " ".join(visible.split())[:80] or "Unnamed app"


def _basic(authorization: str) -> tuple[str, str]:
    from urllib.parse import unquote_plus

    try:
        decoded = base64.b64decode(authorization[6:].strip(), validate=True).decode()
    except ValueError:
        return "", ""
    client_id, _, secret = decoded.partition(":")
    return unquote_plus(client_id), unquote_plus(secret)
