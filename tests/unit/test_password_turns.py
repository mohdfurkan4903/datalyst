"""Checking passwords takes much memory: only a few at once, and few may wait."""

import threading
import time
from concurrent.futures import ThreadPoolExecutor

import pytest

from datalyst.core.exceptions import TooBusyError
from datalyst.security import hash_password, passwords, verify_password
from datalyst.services.public_errors import status_for

PASSWORD = "correct horse battery"


class SlowHasher:
    """Counts how many checks run at the same time."""

    def __init__(self):
        self.lock = threading.Lock()
        self.running = self.most = 0
        self.may_finish = threading.Event()

    def verify(self, password_hash, password):
        with self.lock:
            self.running += 1
            self.most = max(self.most, self.running)
        self.may_finish.wait(10)
        with self.lock:
            self.running -= 1
        return True


def test_few_run_at_once_and_the_rest_wait_or_are_refused(monkeypatch):
    slow = SlowHasher()
    monkeypatch.setattr(passwords, "_hasher", slow)
    places = passwords.CHECKS_AT_ONCE + passwords.MOST_WAITING
    with ThreadPoolExecutor(places) as pool:
        checks = [pool.submit(verify_password, "x", "y") for _ in range(places)]
        while passwords._running_or_waiting._value:
            time.sleep(0.01)
        with pytest.raises(TooBusyError, match="Try again") as refused:
            verify_password("x", "y")
        slow.may_finish.set()
        assert all(check.result() for check in checks)
    assert slow.most == passwords.CHECKS_AT_ONCE
    assert status_for(refused.value) == 429
    assert verify_password("x", "y")  # there is room again


def test_a_wrong_password_gives_its_turn_back():
    password_hash = hash_password(PASSWORD)
    for _ in range(passwords.CHECKS_AT_ONCE + 1):
        assert not verify_password(password_hash, "wrong")
        assert not verify_password("no hash", PASSWORD)
    assert verify_password(password_hash, PASSWORD)
