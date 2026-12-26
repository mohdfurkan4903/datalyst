import logging
import secrets
from collections.abc import Mapping
from datetime import timedelta
from typing import Any

from datalyst.core.exceptions import AuthenticationError
from datalyst.core.models import OAuthClient, OAuthCode
from datalyst.metastore import Metastore
from datalyst.security import Principal
from datalyst.services.auth import AuthService
from datalyst.services.configuration import ConfigService
from datalyst.services.oauth.approval_request import (
    AuthorizationRequest,
    check_resource,
    checked_challenge,
    checked_redirect_uri,
)
from datalyst.services.oauth.approved_user import require_approved_user
from datalyst.services.oauth.client_check import authenticated_client, find_client
from datalyst.services.oauth.exchange import TokenExchange
from datalyst.services.oauth.refusals import OAuthError
from datalyst.services.oauth.registration import client_from

logger = logging.getLogger(__name__)

CODE_LIFETIME = timedelta(minutes=5)
MAX_UNUSED_CLIENTS = 5000


class OAuthService:
    def __init__(
        self, metastore: Metastore, auth: AuthService, config: ConfigService
    ) -> None:
        self._store = metastore.oauth
        self._users = metastore.users
        self._auth = auth
        self._config = config
        self._tokens = TokenExchange(metastore.oauth, metastore.users, config)

    @property
    def enabled(self) -> bool:
        settings = self._config.current()
        return settings.mcp_enabled and settings.mcp_oauth_enabled

    def register(self, metadata: Mapping[str, Any]) -> tuple[OAuthClient, str | None]:
        """Register an app from the metadata it sends; returns its secret too,
        unless it is a public app (which PKCE alone protects)."""
        client = client_from(metadata)
        secret = None if client.auth_method == "none" else secrets.token_urlsafe(32)
        self._store.add_client(client, secret, MAX_UNUSED_CLIENTS)
        return client, secret

    def redirect_target(self, params: Mapping[str, str]) -> tuple[OAuthClient, str]:
        """The app and the address to send the browser back to. Until both are
        known to belong together, nothing may be sent there."""
        client = find_client(self._store, params.get("client_id", ""))
        if client is None:
            raise OAuthError(
                "invalid_client",
                "Datalyst doesn't know this app. Remove Datalyst from the app and "
                "add it again.",
            )
        return client, checked_redirect_uri(client, params.get("redirect_uri"))

    def check_request(
        self, params: Mapping[str, str], issuer: str
    ) -> AuthorizationRequest:
        client, redirect_uri = self.redirect_target(params)
        if params.get("response_type") != "code":
            raise OAuthError(
                "unsupported_response_type", "Only response_type=code is supported."
            )
        challenge = checked_challenge(params)
        check_resource(params.get("resource"), issuer)
        return AuthorizationRequest(
            client, redirect_uri, challenge, params.get("state")
        )

    def approve(
        self, request: AuthorizationRequest, email: str, password: str, address: str
    ) -> str:
        """Sign the user in and give the app a one-time code for them."""
        user, _ = self._auth.login(email, password, address)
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
        client = authenticated_client(self._store, params, authorization)
        check_resource(params.get("resource"), issuer)
        return self._tokens.exchange(client, params)

    def revoke(self, params: Mapping[str, str], authorization: str | None) -> None:
        """Disconnect the app a token belongs to. An unknown token is fine."""
        client = authenticated_client(self._store, params, authorization)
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
            user = require_approved_user(self._users, connection)
        except OAuthError as e:
            raise AuthenticationError("The sign-in has ended; connect again.") from e
        self._store.touch(connection.id)
        return self._auth.principal(user)
