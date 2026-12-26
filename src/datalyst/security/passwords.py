from collections.abc import Iterator
from contextlib import contextmanager
from threading import BoundedSemaphore

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

from datalyst.core.exceptions import ConfigurationError, TooBusyError
from datalyst.core.names import visible

MIN_PASSWORD_LENGTH = 10

# A check takes 64 MB on purpose, so that guessing is slow. Many at once would use up
# the server's memory, and waiting ones the threads that other requests need.
CHECKS_AT_ONCE = 2
MOST_WAITING = 30

_hasher = PasswordHasher()
_running = BoundedSemaphore(CHECKS_AT_ONCE)
_running_or_waiting = BoundedSemaphore(CHECKS_AT_ONCE + MOST_WAITING)


@contextmanager
def _a_turn() -> Iterator[None]:
    if not _running_or_waiting.acquire(blocking=False):
        raise TooBusyError(
            "Many people are signing in right now. Try again in a moment."
        )
    try:
        with _running:
            yield
    finally:
        _running_or_waiting.release()


def check_password_strength(password: str) -> None:
    if len(password) < MIN_PASSWORD_LENGTH:
        raise ConfigurationError(
            f"Passwords need at least {MIN_PASSWORD_LENGTH} characters."
        )
    if not visible(password):
        raise ConfigurationError("A password can't be made only of spaces.")


def hash_password(password: str) -> str:
    check_password_strength(password)
    with _a_turn():
        return _hasher.hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    try:
        with _a_turn():
            return _hasher.verify(password_hash, password)
    except (VerificationError, InvalidHashError):
        return False


def needs_rehash(password_hash: str) -> bool:
    return _hasher.check_needs_rehash(password_hash)
