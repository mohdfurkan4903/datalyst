import secrets
from collections.abc import Mapping
from datetime import timedelta
from typing import Any

from datalyst.core.models import OAuthClient
from datalyst.metastore.repositories import OAuthRepository, UserRepository
from datalyst.metastore.repositories.oauth import NewTokens
from datalyst.services.configuration import ConfigService
from datalyst.services.oauth.approved_user import require_approved_user
from datalyst.services.oauth.pkce import is_proof
from datalyst.services.oauth.refusals import OAuthError, invalid_grant

SCOPE = "datalyst"
ACCESS_PREFIX = "dlso_"
REFRESH_PREFIX = "dlsr_"
ACCESS_LIFETIME = timedelta(hours=1)
REFRESH_LIFETIME = timedelta(days=30)
REFRESH_GRACE = timedelta(seconds=60)


def is_app_token(token: str) -> bool:
    return token.startswith(ACCESS_PREFIX)


class TokenExchange:
    """New tokens for a one-time code or for a refresh token."""

    def __init__(
        self, store: OAuthRepository, users: UserRepository, config: ConfigService
    ) -> None:
        self._store = store
        self._users = users
        self._config = config

    def exchange(
        self, client: OAuthClient, params: Mapping[str, str]
    ) -> dict[str, Any]:
        tokens = NewTokens(
            access=ACCESS_PREFIX + secrets.token_urlsafe(32),
            refresh=REFRESH_PREFIX + secrets.token_urlsafe(32),
            access_lifetime=ACCESS_LIFETIME,
            refresh_lifetime=REFRESH_LIFETIME,
        )
        match params.get("grant_type"):
            case "authorization_code":
                is_stored = self._redeem_code(client, params, tokens)
            case "refresh_token":
                is_stored = self._replace_tokens(client, params, tokens)
            case _:
                raise OAuthError(
                    "unsupported_grant_type",
                    "Use grant_type authorization_code or refresh_token.",
                )
        if not is_stored:
            raise invalid_grant()
        return _token_response(tokens)

    def _redeem_code(
        self, client: OAuthClient, params: Mapping[str, str], tokens: NewTokens
    ) -> bool:
        code = params.get("code", "")
        self._check_code(client, code, params)
        connection_lifetime = timedelta(days=self._config.current().mcp_token_max_days)
        return self._store.redeem_code(code, tokens, connection_lifetime)

    def _check_code(
        self, client: OAuthClient, code: str, params: Mapping[str, str]
    ) -> None:
        grant = self._store.code(code)
        if grant is None or grant.client_id != client.id or grant.expired:
            raise invalid_grant()
        # An app may leave the address out, but not send another one.
        if params.get("redirect_uri", grant.redirect_uri) != grant.redirect_uri:
            raise invalid_grant()
        if not is_proof(params.get("code_verifier", ""), grant.code_challenge):
            raise invalid_grant()
        require_approved_user(self._users, grant)

    def _replace_tokens(
        self, client: OAuthClient, params: Mapping[str, str], tokens: NewTokens
    ) -> bool:
        refresh = params.get("refresh_token", "")
        connection = self._store.connection_of(refresh, "refresh")
        if connection is None or connection.client_id != client.id:
            raise invalid_grant()
        require_approved_user(self._users, connection)
        return self._store.rotate(refresh, tokens, REFRESH_GRACE)


def _token_response(tokens: NewTokens) -> dict[str, Any]:
    return {
        "access_token": tokens.access,
        "token_type": "Bearer",
        "expires_in": int(tokens.access_lifetime.total_seconds()),
        "refresh_token": tokens.refresh,
        "scope": SCOPE,
    }
