import queue
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager

import oracledb

from datalyst.connectors.oracle.errors import ERRORS
from datalyst.core.exceptions import ALL_CONNECTIONS_BUSY

# An idle connection is checked before reuse only after this long.
CHECK_AFTER_IDLE_SECONDS = 30


class ConnectionPool:
    """A few reusable connections, each lent for one read-only transaction."""

    def __init__(
        self, connect: Callable[[], oracledb.Connection], size: int, wait_seconds: float
    ) -> None:
        self._connect = connect
        self._wait_seconds = wait_seconds
        # Each with the time it was given back.
        self._idle: queue.LifoQueue[tuple[oracledb.Connection, float]] = (
            queue.LifoQueue()
        )
        self._slots = threading.BoundedSemaphore(size)
        self._closed = False

    @contextmanager
    def lease(self) -> Iterator[oracledb.Connection]:
        if not self._slots.acquire(timeout=self._wait_seconds):
            raise oracledb.OperationalError(ALL_CONNECTIONS_BUSY)
        connection = None
        try:
            connection = self._take()
            with connection.cursor() as cursor:
                cursor.execute("SET TRANSACTION READ ONLY")
            yield connection
        finally:
            if connection is not None:
                self._give_back(connection)
            self._slots.release()

    def close(self) -> None:
        self._closed = True
        while True:
            try:
                connection, _ = self._idle.get_nowait()
            except queue.Empty:
                return
            close_quietly(connection)

    def _take(self) -> oracledb.Connection:
        while True:
            try:
                connection, returned_at = self._idle.get_nowait()
            except queue.Empty:
                return self._connect()
            idle_seconds = time.monotonic() - returned_at
            if idle_seconds < CHECK_AFTER_IDLE_SECONDS or _is_alive(connection):
                return connection
            close_quietly(connection)

    def _give_back(self, connection: oracledb.Connection) -> None:
        try:
            connection.rollback()  # ends the transaction
        except ERRORS:
            close_quietly(connection)
            return
        if self._closed:
            close_quietly(connection)
        else:
            self._idle.put((connection, time.monotonic()))


def close_quietly(connection: oracledb.Connection) -> None:
    try:
        connection.close()
    except ERRORS:
        pass


def _is_alive(connection: oracledb.Connection) -> bool:
    try:
        connection.ping()
        return True
    except ERRORS:
        return False
