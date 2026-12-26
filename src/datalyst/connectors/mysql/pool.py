import queue
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager

import pymysql

from datalyst.connectors.mysql.row_limit import RowLimitConnection
from datalyst.core.exceptions import ALL_CONNECTIONS_BUSY


class Lease:
    def __init__(self, connection: RowLimitConnection) -> None:
        self.connection = connection
        self.is_discarded = False

    def discard(self) -> None:
        """Closes the connection when it is given back, instead of keeping it."""
        self.is_discarded = True


class ConnectionPool:
    """A few reusable connections; PyMySQL ships none of its own."""

    def __init__(
        self, connect: Callable[[], RowLimitConnection], size: int, wait_seconds: float
    ) -> None:
        self._connect = connect
        self._wait_seconds = wait_seconds
        self._idle: queue.LifoQueue[RowLimitConnection] = queue.LifoQueue()
        self._slots = threading.BoundedSemaphore(size)
        self._closed = False

    @contextmanager
    def lease(self) -> Iterator[Lease]:
        if not self._slots.acquire(timeout=self._wait_seconds):
            raise pymysql.OperationalError(0, ALL_CONNECTIONS_BUSY)
        try:
            lease = Lease(self._take())
            try:
                yield lease
            except (pymysql.OperationalError, pymysql.InterfaceError):
                lease.discard()
                raise
            finally:
                self._give_back(lease)
        finally:
            self._slots.release()

    def close(self) -> None:
        self._closed = True
        while True:
            try:
                connection = self._idle.get_nowait()
            except queue.Empty:
                return
            close_quietly(connection)

    def _take(self) -> RowLimitConnection:
        while True:
            try:
                connection = self._idle.get_nowait()
            except queue.Empty:
                return self._connect()
            if _is_alive(connection):
                return connection
            close_quietly(connection)

    def _give_back(self, lease: Lease) -> None:
        if lease.is_discarded or self._closed:
            close_quietly(lease.connection)
        else:
            self._idle.put(lease.connection)


def close_quietly(connection: pymysql.Connection) -> None:
    try:
        connection.close()
    except pymysql.MySQLError:
        pass


def _is_alive(connection: pymysql.Connection) -> bool:
    try:
        connection.ping(reconnect=False)
        return True
    except pymysql.MySQLError:
        return False
