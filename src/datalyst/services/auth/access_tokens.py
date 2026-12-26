import secrets
from datetime import UTC, datetime, timedelta

from datalyst.core.exceptions import (
    AuthenticationError,
    ConfigurationError,
    NotFoundError,
)
from datalyst.core.models import AccessToken, User
from datalyst.metastore.repositories import AccessTokenRepository, UserRepository

# Recognisable, so secret scanners and people can tell them apart from sign-in
# tokens, and a few per user.
TOKEN_PREFIX = "dlst_"
TOKEN_SHOWN_CHARS = 12
MAX_NAME_CHARS = 100
MAX_TOKENS_PER_USER = 20


def is_access_token(token: str) -> bool:
    return token.startswith(TOKEN_PREFIX)


class AccessTokens:
    """Access tokens for AI tools."""

    def __init__(self, tokens: AccessTokenRepository, users: UserRepository) -> None:
        self._tokens = tokens
        self._users = users

    def create(
        self, user: User, name: str, days: int, max_days: int
    ) -> tuple[AccessToken, str]:
        """A new access token for ``user``; the secret is returned only here."""
        name = " ".join(name.replace("\x00", "").split())
        if not name:
            raise ConfigurationError(
                "Give the token a name, such as the tool it is for."
            )
        if not 1 <= days <= max_days:
            raise ConfigurationError(f"A token can last between 1 and {max_days} days.")
        secret = TOKEN_PREFIX + secrets.token_urlsafe(32)
        token = self._tokens.create(
            user.id,
            name[:MAX_NAME_CHARS],
            secret,
            secret[:TOKEN_SHOWN_CHARS],
            datetime.now(UTC) + timedelta(days=days),
            MAX_TOKENS_PER_USER,
        )
        return token, secret

    def user_of(self, secret: str) -> User:
        """The user a valid token acts for. Notes that the token was used."""
        token = self._tokens.find(secret) if is_access_token(secret) else None
        if token is None:
            raise AuthenticationError("Invalid access token.")
        if token.expires_at <= datetime.now(UTC):
            raise AuthenticationError(
                "This access token has expired; create a new one in Datalyst."
            )
        try:
            user = self._users.get(token.user_id)
        except NotFoundError as e:
            raise AuthenticationError("Invalid access token.") from e
        if not user.active:
            raise AuthenticationError("This account is blocked.")
        self._tokens.touch(token.id)
        return user
