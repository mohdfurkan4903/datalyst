from collections import OrderedDict
from dataclasses import dataclass
from threading import Lock
from time import monotonic

MOST_EMAILS = 10_000
MOST_EMAIL_CHARS = 320


@dataclass(frozen=True)
class _Tries:
    since_lock: int = 0
    locked_until: float = 0.0


class UnknownEmails:
    """Counts sign-ins with emails nobody has, in the memory of this process."""

    def __init__(self, most_tries: int, lock_seconds: float) -> None:
        self._most_tries = most_tries
        self._lock_seconds = lock_seconds
        self._tries: OrderedDict[str, _Tries] = OrderedDict()  # latest email last
        self._lock = Lock()

    def is_locked(self, email: str) -> bool:
        """Counts the try when the email is not locked."""
        key, now = email.strip().lower()[:MOST_EMAIL_CHARS], monotonic()
        with self._lock:
            tries = self._tries.pop(key, _Tries())
            is_locked = tries.locked_until > now
            self._tries[key] = tries if is_locked else self._with_one_more(tries, now)
            while len(self._tries) > MOST_EMAILS:
                self._tries.popitem(last=False)
        return is_locked

    def _with_one_more(self, tries: _Tries, now: float) -> _Tries:
        count = tries.since_lock + 1
        if count >= self._most_tries:
            return _Tries(0, now + self._lock_seconds)
        return _Tries(count, tries.locked_until)
