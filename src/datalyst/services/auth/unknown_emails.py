from collections import OrderedDict
from dataclasses import dataclass
from threading import Lock
from time import monotonic

MOST_KEPT = 10_000
MOST_EMAIL_CHARS = 320


@dataclass(frozen=True)
class _Tries:
    since_lock: int = 0
    locked_until: float = 0.0


class _Counter:
    def __init__(self, most_tries: int, lock_seconds: float) -> None:
        self._most_tries = most_tries
        self._lock_seconds = lock_seconds
        self._tries: OrderedDict[tuple[str, ...], _Tries] = OrderedDict()  # latest last

    def is_locked(self, key: tuple[str, ...]) -> bool:
        return self._tries.get(key, _Tries()).locked_until > monotonic()

    def add(self, key: tuple[str, ...]) -> None:
        tries = self._tries.pop(key, _Tries())
        count = tries.since_lock + 1
        if count >= self._most_tries:
            tries = _Tries(0, monotonic() + self._lock_seconds)
        else:
            tries = _Tries(count, tries.locked_until)
        self._tries[key] = tries
        while len(self._tries) > MOST_KEPT:
            self._tries.popitem(last=False)


class UnknownEmails:
    """Counts sign-ins with emails nobody has, in the memory of this process."""

    def __init__(self, most_from_address: int, most: int, lock_seconds: float) -> None:
        self._by_address = _Counter(most_from_address, lock_seconds)
        self._by_email = _Counter(most, lock_seconds)
        self._lock = Lock()

    def is_locked(self, email: str, address: str) -> bool:
        """Counts the try when the email is not locked."""
        email = email.strip().lower()[:MOST_EMAIL_CHARS]
        with self._lock:
            if self._by_email.is_locked((email,)) or self._by_address.is_locked(
                (email, address)
            ):
                return True
            self._by_email.add((email,))
            self._by_address.add((email, address))
        return False
