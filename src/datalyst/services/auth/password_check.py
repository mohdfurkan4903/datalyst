import logging
from datetime import timedelta

from datalyst.core.exceptions import AuthenticationError
from datalyst.core.models import User
from datalyst.metastore.repositories import UserRepository
from datalyst.security import hash_password, verify_password
from datalyst.services.auth.unknown_emails import UnknownEmails

logger = logging.getLogger(__name__)

# Checked where there is no password to check, so that an answer takes as long and
# doesn't tell who has an account.
_DUMMY_HASH = hash_password("timing-equaliser-password")
# Guessing passwords: after this many wrong ones in a row the account is locked.
MAX_FAILED_LOGINS = 10
LOCK_MINUTES = 15
WRONG_LOGIN = "Wrong email or password."
TOO_MANY = (
    f"Too many wrong passwords. Try again in {LOCK_MINUTES} minutes, or ask an admin "
    "to reset your password."
)


class PasswordCheck:
    """Wrong passwords count together, wherever they are typed, so that none
    of the places can be used to guess."""

    def __init__(self, users: UserRepository) -> None:
        self._users = users
        self._unknown_emails = UnknownEmails(MAX_FAILED_LOGINS, LOCK_MINUTES * 60)

    def require_password(
        self, user: User, password_hash: str, typed: str, if_wrong: str
    ) -> None:
        if self._users.locked_until(user.id):
            verify_password(_DUMMY_HASH, typed)
            logger.info("Sign-in refused: the account of %s is locked", user.email)
            raise AuthenticationError(TOO_MANY)
        if not verify_password(password_hash, typed):
            self._users.record_failed_login(
                user.id, MAX_FAILED_LOGINS, timedelta(minutes=LOCK_MINUTES)
            )
            logger.warning("Wrong password for %s", user.email)
            raise AuthenticationError(if_wrong)

    def refusal_of_unknown(self, email: str, typed: str) -> AuthenticationError:
        """The answer to an email nobody has. Finding it counts as a try and takes
        as long as checking a password."""
        verify_password(_DUMMY_HASH, typed)
        # Not which: people type their password there by mistake.
        logger.info("Sign-in refused: nobody has that email")
        # Locked like a real account, or the lock would tell who has one.
        if self._unknown_emails.is_locked(email):
            return AuthenticationError(TOO_MANY)
        return AuthenticationError(WRONG_LOGIN)
