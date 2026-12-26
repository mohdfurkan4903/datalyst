from datalyst.core.exceptions import AuthenticationError, NotFoundError
from datalyst.core.models import AccessToken, Role, User
from datalyst.metastore import Metastore
from datalyst.security import Principal, TokenService, hash_password, needs_rehash
from datalyst.services.auth.access_tokens import AccessTokens, is_access_token
from datalyst.services.auth.password_check import WRONG_LOGIN, PasswordCheck


class AuthService:
    def __init__(self, metastore: Metastore, tokens: TokenService) -> None:
        self._users = metastore.users
        self._sources = metastore.sources
        self._tokens = tokens
        self._ended_sessions = metastore.ended_sessions
        self._password_check = PasswordCheck(metastore.wrong_passwords)
        self._access_tokens = AccessTokens(metastore.tokens, metastore.users)

    @property
    def tokens(self) -> TokenService:
        return self._tokens

    # Setting up

    def needs_setup(self) -> bool:
        return not self._users.exist()

    def set_up(self, email: str, password: str, name: str = "") -> tuple[User, str]:
        """Create the first admin on a new installation and sign them in."""
        user = self._users.create_first_admin(email, hash_password(password), name)
        self._users.record_login(user.id)
        return user, self._tokens.issue(user)

    def create_user(
        self, email: str, password: str, name: str = "", role: Role = Role.ANALYST
    ) -> User:
        return self._users.create(email, hash_password(password), name, role)

    # Passwords

    def login(self, email: str, password: str, address: str) -> tuple[User, str]:
        """The user, and the token that keeps them signed in. ``address`` is where the
        request came from."""
        # Postgres can't look up text with NUL characters, only fail.
        found = None if "\x00" in email else self._users.credentials(email)
        if found is None:
            raise self._password_check.refusal_of_unknown(email, password, address)
        user, password_hash = found
        self._password_check.require_password(
            user, password_hash, password, WRONG_LOGIN, address
        )
        if not user.active:
            raise AuthenticationError(WRONG_LOGIN)
        rehashed = hash_password(password) if needs_rehash(password_hash) else None
        self._users.record_login(user.id, rehashed)
        return user, self._tokens.issue(user)

    def sign_out(self, token: str) -> None:
        """Ends this sign-in everywhere it is used, such as in another tab."""
        self._ended_sessions.add(token, self._tokens.verify(token).expires_at)

    def change_password(self, user: User, current: str, new: str, address: str) -> None:
        found = self._users.credentials(user.email)
        if found is None:
            raise AuthenticationError("This account no longer exists.")
        _, password_hash = found
        self._password_check.require_password(
            user, password_hash, current, "The current password is wrong.", address
        )
        self._users.set_password(user.id, hash_password(new))

    # Tokens

    def authenticate(self, token: str) -> Principal:
        """A web or API sign-in. Access tokens are refused here: they only open
        the MCP server, so a token given to an AI tool cannot manage anything."""
        if is_access_token(token):
            raise AuthenticationError(
                "Access tokens only work with the MCP server; sign in instead."
            )
        claims = self._tokens.verify(token)
        if self._ended_sessions.has(token):
            raise AuthenticationError("Session ended; sign in again.")
        try:
            user = self._users.get(claims.user_id)
        except NotFoundError as e:
            raise AuthenticationError("This account no longer exists.") from e
        if not user.active or user.token_version != claims.version:
            raise AuthenticationError("Session ended; sign in again.")
        return self.principal(user)

    def create_access_token(
        self, user: User, name: str, days: int, max_days: int
    ) -> tuple[AccessToken, str]:
        """A new access token for ``user``; the secret is returned only here."""
        return self._access_tokens.create(user, name, days, max_days)

    def authenticate_access_token(self, secret: str) -> Principal:
        """The user an AI tool acts for, with their current role and access."""
        return self.principal(self._access_tokens.user_of(secret))

    def principal(self, user: User) -> Principal:
        """The user with the sources they may use; an admin may use all."""
        if user.role == Role.ADMIN:
            return Principal(user=user, sources=frozenset())
        return Principal(user=user, sources=frozenset(self._sources.usable_by(user.id)))
