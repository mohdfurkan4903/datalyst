import logging
from datetime import timedelta

from datalyst.core.exceptions import AuthenticationError
from datalyst.core.models import User
from datalyst.metastore.repositories import WrongPasswordRepository
from datalyst.security import hash_password, verify_password
from datalyst.services.auth.unknown_emails import UnknownEmails

logger = logging.getLogger(__name__)

# Checked where there is no password to check, so that an answer takes as long and
# doesn't tell who has an account.
_DUMMY_HASH = hash_password("timing-equaliser-password")
# Guessing passwords: after this many wrong ones in a row the account is locked, first
# for the address they came from, so that nobody can lock a person out from elsewhere,
# and with many addresses for everyone.
MOST_FROM_ADDRESS = 10
MOST_FROM_ALL = 50
LOCK_MINUTES = 15
WRONG_LOGIN = "Wrong email or password."
TOO_MANY = (
    f"Too many wrong passwords. Try again in {LOCK_MINUTES} minutes, or ask an admin "
    "to reset your password."
)


class PasswordCheck:
    """Wrong passwords count together, wherever they are typed, so that none
    of the places can be used to guess."""

    def __init__(self, wrong_passwords: WrongPasswordRepository) -> None:
        self._wrong_passwords = wrong_passwords
        self._unknown_emails = UnknownEmails(
            MOST_FROM_ADDRESS, MOST_FROM_ALL, LOCK_MINUTES * 60
        )

    def require_password(
        self, user: User, password_hash: str, typed: str, if_wrong: str, address: str
    ) -> None:
        if self._wrong_passwords.is_locked(user.id, address):
            verify_password(_DUMMY_HASH, typed)
            logger.info(
                "Sign-in from %s refused: the account of %s is locked",
                address,
                user.email,
            )
            raise AuthenticationError(TOO_MANY)
        if not verify_password(password_hash, typed):
            self._wrong_passwords.add(
                user.id,
                address,
                most_from_address=MOST_FROM_ADDRESS,
                most=MOST_FROM_ALL,
                lock_for=timedelta(minutes=LOCK_MINUTES),
            )
            logger.warning("Wrong password for %s from %s", user.email, address)
            raise AuthenticationError(if_wrong)
        self._wrong_passwords.forget(user.id, address)

    def refusal_of_unknown(
        self, email: str, typed: str, address: str
    ) -> AuthenticationError:
        """The answer to an email nobody has. Finding it counts as a try and takes
        as long as checking a password."""
        verify_password(_DUMMY_HASH, typed)
        # Not which: people type their password there by mistake.
        logger.info("Sign-in from %s refused: nobody has that email", address)
        # Locked like a real account, or the lock would tell who has one.
        if self._unknown_emails.is_locked(email, address):
            return AuthenticationError(TOO_MANY)
        return AuthenticationError(WRONG_LOGIN)
