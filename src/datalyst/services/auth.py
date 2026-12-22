import secrets
from collections import OrderedDict
from datetime import UTC, datetime, timedelta
from threading import Lock
from time import monotonic

from datalyst.core.exceptions import (
    AuthenticationError,
    ConfigurationError,
    NotFoundError,
)
from datalyst.core.models import AccessToken, Role, User
from datalyst.metastore import Metastore
from datalyst.security import (
    Principal,
    TokenService,
    hash_password,
    needs_rehash,
    verify_password,
)

_DUMMY_HASH = hash_password("timing-equaliser-password")
# Guessing passwords: after this many wrong ones in a row the account is locked.
MAX_FAILED_LOGINS = 10
LOCK_MINUTES = 15
# Access tokens for AI tools: recognisable (so secret scanners and people can
# tell them apart from sign-in tokens), and a few per user.
TOKEN_PREFIX = "dlst_"
TOKEN_SHOWN_CHARS = 12
MAX_TOKENS_PER_USER = 20


def is_access_token(token: str) -> bool:
    return token.startswith(TOKEN_PREFIX)


TOO_MANY = (
    f"Too many wrong passwords. Try again in {LOCK_MINUTES} minutes, or ask an admin "
    "to reset your password."
)


class _Strangers:
    """Counts sign-ins with emails nobody has, in the memory of this process."""

    MOST = 10_000

    def __init__(self) -> None:
        self._tries: OrderedDict[str, tuple[int, float]] = OrderedDict()
        self._lock = Lock()

    def locked(self, email: str) -> bool:
        """Whether this email is locked now. Counts the try when it is not."""
        key, now = email.strip().lower()[:320], monotonic()
        with self._lock:
            tries, until = self._tries.pop(key, (0, 0.0))
            locked = until > now
            if not locked:
                tries += 1
                if tries >= MAX_FAILED_LOGINS:
                    tries, until = 0, now + LOCK_MINUTES * 60
            self._tries[key] = (tries, until)
            while len(self._tries) > self.MOST:
                self._tries.popitem(last=False)
        return locked


class AuthService:
    def __init__(self, metastore: Metastore, tokens: TokenService) -> None:
        self._metastore = metastore
        self._tokens = tokens
        self._strangers = _Strangers()

    @property
    def tokens(self) -> TokenService:
        return self._tokens

    def login(self, email: str, password: str) -> tuple[User, str]:
        # Postgres can't look up text with NUL characters, only fail.
        known = "\x00" not in email
        found = self._metastore.users.credentials(email) if known else None
        if found is None:
            verify_password(_DUMMY_HASH, password)
            # Locked like a real account, or the lock would tell who has one.
            if self._strangers.locked(email):
                raise AuthenticationError(TOO_MANY)
            raise AuthenticationError("Wrong email or password.")
        user, password_hash = found
        self._check(user, password_hash, password, "Wrong email or password.")
        if not user.active:
            raise AuthenticationError("Wrong email or password.")
        rehashed = hash_password(password) if needs_rehash(password_hash) else None
        self._metastore.users.record_login(user.id, rehashed)
        return user, self._tokens.issue(user)

    def needs_setup(self) -> bool:
        return not self._metastore.users.exist()

    def set_up(self, email: str, password: str, name: str = "") -> tuple[User, str]:
        """Create the first admin on a new installation and sign them in."""
        user = self._metastore.users.create_first_admin(
            email, hash_password(password), name
        )
        self._metastore.users.record_login(user.id)
        return user, self._tokens.issue(user)

    def authenticate(self, token: str) -> Principal:
        """A web or API sign-in. Access tokens are refused here: they only open
        the MCP server, so a token given to an AI tool cannot manage anything."""
        if is_access_token(token):
            raise AuthenticationError(
                "Access tokens only work with the MCP server; sign in instead."
            )
        claims = self._tokens.verify(token)
        try:
            user = self._metastore.users.get(claims.user_id)
        except NotFoundError as e:
            raise AuthenticationError("This account no longer exists.") from e
        if not user.active or user.token_version != claims.version:
            raise AuthenticationError("Session ended; sign in again.")
        return self.principal(user)

    def create_access_token(
        self, user: User, name: str, days: int, max_days: int
    ) -> tuple[AccessToken, str]:
        """A new access token for ``user``; the secret is returned only here."""
        name = " ".join(name.split())
        if not name:
            raise ConfigurationError(
                "Give the token a name, such as the tool it is for."
            )
        if not 1 <= days <= max_days:
            raise ConfigurationError(f"A token can last between 1 and {max_days} days.")
        secret = TOKEN_PREFIX + secrets.token_urlsafe(32)
        token = self._metastore.tokens.create(
            user.id,
            name[:100],
            secret,
            secret[:TOKEN_SHOWN_CHARS],
            datetime.now(UTC) + timedelta(days=days),
            MAX_TOKENS_PER_USER,
        )
        return token, secret

    def authenticate_access_token(self, secret: str) -> Principal:
        """The user an AI tool acts for, with their current role and access."""
        token = self._metastore.tokens.find(secret) if is_access_token(secret) else None
        if token is None:
            raise AuthenticationError("Invalid access token.")
        if token.expires_at <= datetime.now(UTC):
            raise AuthenticationError(
                "This access token has expired; create a new one in Datalyst."
            )
        try:
            user = self._metastore.users.get(token.user_id)
        except NotFoundError as e:
            raise AuthenticationError("Invalid access token.") from e
        if not user.active:
            raise AuthenticationError("This account is blocked.")
        self._metastore.tokens.touch(token.id)
        return self.principal(user)

    def principal(self, user: User) -> Principal:
        sources = (
            frozenset()
            if user.role == Role.ADMIN
            else frozenset(self._metastore.sources.usable_by(user.id))
        )
        return Principal(user=user, sources=sources)

    def change_password(self, user: User, current: str, new: str) -> None:
        found = self._metastore.users.credentials(user.email)
        if found is None:
            raise AuthenticationError("This account no longer exists.")
        self._check(user, found[1], current, "The current password is wrong.")
        self._metastore.users.set_password(user.id, hash_password(new))

    def _check(self, user: User, password_hash: str, typed: str, wrong: str) -> None:
        """Wrong passwords count together, wherever they are typed, so that none
        of the places can be used to guess."""
        if self._metastore.users.locked_until(user.id):
            verify_password(_DUMMY_HASH, typed)
            raise AuthenticationError(TOO_MANY)
        if not verify_password(password_hash, typed):
            self._metastore.users.record_failed_login(
                user.id, MAX_FAILED_LOGINS, timedelta(minutes=LOCK_MINUTES)
            )
            raise AuthenticationError(wrong)

    def create_user(
        self, email: str, password: str, name: str = "", role: Role = Role.ANALYST
    ) -> User:
        return self._metastore.users.create(email, hash_password(password), name, role)
