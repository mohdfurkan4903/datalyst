from datetime import timedelta

from datalyst.core.exceptions import AuthenticationError, NotFoundError
from datalyst.core.models import Role, User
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


class AuthService:
    def __init__(self, metastore: Metastore, tokens: TokenService) -> None:
        self._metastore = metastore
        self._tokens = tokens

    @property
    def tokens(self) -> TokenService:
        return self._tokens

    def login(self, email: str, password: str) -> tuple[User, str]:
        found = self._metastore.users.credentials(email)
        if found is None:
            verify_password(_DUMMY_HASH, password)
            raise AuthenticationError("Wrong email or password.")
        user, password_hash = found
        if self._metastore.users.locked_until(user.id):
            verify_password(_DUMMY_HASH, password)
            raise AuthenticationError(
                "Too many failed sign-ins. Try again in "
                f"{LOCK_MINUTES} minutes, or ask an admin to reset your password."
            )
        if not verify_password(password_hash, password):
            self._metastore.users.record_failed_login(
                user.id, MAX_FAILED_LOGINS, timedelta(minutes=LOCK_MINUTES)
            )
            raise AuthenticationError("Wrong email or password.")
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
        claims = self._tokens.verify(token)
        try:
            user = self._metastore.users.get(claims.user_id)
        except NotFoundError as e:
            raise AuthenticationError("This account no longer exists.") from e
        if not user.active or user.token_version != claims.version:
            raise AuthenticationError("Session ended; sign in again.")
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
        if found is None or not verify_password(found[1], current):
            raise AuthenticationError("The current password is wrong.")
        self._metastore.users.set_password(user.id, hash_password(new))

    def create_user(
        self, email: str, password: str, name: str = "", role: Role = Role.ANALYST
    ) -> User:
        return self._metastore.users.create(email, hash_password(password), name, role)
