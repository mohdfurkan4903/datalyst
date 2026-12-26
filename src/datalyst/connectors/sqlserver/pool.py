import queue
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager

import pytds
from OpenSSL import SSL

from datalyst.connectors.sqlserver.errors import ERRORS
from datalyst.core.exceptions import ALL_CONNECTIONS_BUSY

# An idle connection is checked before reuse only after this long; a fresh
# one is trusted, and a dead one fails the query, which drops it.
CHECK_AFTER_IDLE_SECONDS = 30


class Lease:
    def __init__(self, connection: pytds.Connection) -> None:
        self.connection = connection
        self.broken = False

    @contextmanager
    def cursor(self) -> Iterator[pytds.Cursor]:
        """A cursor for one query, which is undone afterwards."""
        cursor = self.connection.cursor()
        try:
            yield cursor
        finally:
            self.undo()

    def discard(self) -> None:
        self.broken = True

    def undo(self) -> None:
        """Undo whatever the query did, and end its transaction."""
        if self.broken:
            return
        try:
            self.connection.rollback()
        except ERRORS:
            self.broken = True


class ConnectionPool:
    """A few reusable connections; each lease ends with a rollback."""

    def __init__(
        self, connect: Callable[[], pytds.Connection], size: int, wait_seconds: float
    ) -> None:
        self._connect = connect
        self._wait_seconds = wait_seconds
        # Idle connections with the time they were given back.
        self._idle: queue.LifoQueue[tuple[pytds.Connection, float]] = queue.LifoQueue()
        self._slots = threading.BoundedSemaphore(size)
        self._closed = False

    @contextmanager
    def lease(self) -> Iterator[Lease]:
        if self._closed:
            raise pytds.OperationalError("The connection was closed, try again.")
        if not self._slots.acquire(timeout=self._wait_seconds):
            raise pytds.OperationalError(ALL_CONNECTIONS_BUSY)
        lease = None
        try:
            lease = Lease(self._take())
            yield lease
        except (OSError, SSL.Error):
            # The network, a timeout or TLS: the connection is in an unknown state.
            if lease:
                lease.discard()
            raise
        except pytds.Error:
            # A query error. The connection is reused if a rollback works.
            if lease:
                lease.undo()
            raise
        finally:
            if lease:
                self._give_back(lease)
            self._slots.release()

    def close(self) -> None:
        self._closed = True
        while True:
            try:
                close_quietly(self._idle.get_nowait()[0])
            except queue.Empty:
                return

    def _take(self) -> pytds.Connection:
        while True:
            try:
                connection, returned = self._idle.get_nowait()
            except queue.Empty:
                return self._connect()
            is_fresh = time.monotonic() - returned < CHECK_AFTER_IDLE_SECONDS
            if is_fresh or _is_alive(connection):
                return connection
            close_quietly(connection)

    def _give_back(self, lease: Lease) -> None:
        if lease.broken or self._closed:
            close_quietly(lease.connection)
        else:
            self._idle.put((lease.connection, time.monotonic()))


def close_quietly(connection: pytds.Connection) -> None:
    try:
        connection.close()
    except (*ERRORS, AttributeError):
        pass


def _is_alive(connection: pytds.Connection) -> bool:
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
            cursor.fetchall()
        return True
    except ERRORS:
        return False
