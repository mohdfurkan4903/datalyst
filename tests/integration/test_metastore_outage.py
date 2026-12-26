"""Datalyst's own database goes away for a while and comes back."""

import socket
import threading
import time
from urllib.parse import urlsplit

import pytest
from psycopg_pool import PoolTimeout

from datalyst.metastore.pool import create_pool

pytestmark = pytest.mark.integration


class Gate:
    """Passes connections on to a server while it is open."""

    def __init__(self, host: str, port: int) -> None:
        self._server = (host, port)
        self._open_connections: list[socket.socket] = []
        self.port = 0
        self.open()

    def open(self) -> None:
        self._listener = socket.create_server(("127.0.0.1", self.port))
        self.port = self._listener.getsockname()[1]
        threading.Thread(
            target=self._accept, args=[self._listener], daemon=True
        ).start()

    def shut(self) -> None:
        # Closing alone would leave the accept of the other thread waiting.
        with socket.create_connection(("127.0.0.1", self.port)):
            self._listener.close()
        for connection in self._open_connections:
            try:
                connection.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            connection.close()
        self._open_connections.clear()

    def _accept(self, listener: socket.socket) -> None:
        while True:
            try:
                near, _ = listener.accept()
            except OSError:
                return
            far = socket.create_connection(self._server)
            self._open_connections += [near, far]
            for source, target in ((near, far), (far, near)):
                threading.Thread(
                    target=_copy, args=[source, target], daemon=True
                ).start()


def _copy(source: socket.socket, target: socket.socket) -> None:
    try:
        while data := source.recv(65536):
            target.sendall(data)
        target.shutdown(socket.SHUT_WR)
    except OSError:
        pass


@pytest.fixture
def gate(database_url):
    server = urlsplit(database_url)
    gate = Gate(server.hostname, server.port or 5432)
    yield gate
    gate.shut()


def _answers(pool) -> bool:
    with pool.connection() as conn:
        return conn.execute("SELECT 1 AS n").fetchone()["n"] == 1


def test_an_outage_is_told_soon_and_ends_soon(gate, database_url):
    server = urlsplit(database_url)
    here = server._replace(
        netloc=f"{server.netloc.rpartition('@')[0]}@127.0.0.1:{gate.port}"
    )
    with create_pool(here.geturl(), max_size=2, timeout=10) as pool:
        assert _answers(pool)
        gate.shut()
        started = time.monotonic()
        for _ in range(4):  # as a page does
            with pytest.raises(PoolTimeout):
                _answers(pool)
        assert time.monotonic() - started < 5  # it was 40
        time.sleep(6)  # the pool's own attempts are far apart by now
        gate.open()
        started = time.monotonic()
        while True:
            try:
                assert _answers(pool)
                break
            except PoolTimeout:
                assert time.monotonic() - started < 6
                time.sleep(0.2)


def test_waiting_for_a_busy_pool_is_no_outage(database_url):
    with create_pool(database_url, max_size=1, timeout=6) as pool:
        with pool.connection():
            with pytest.raises(PoolTimeout), pool.connection(timeout=0.3):
                pass
            done = threading.Event()
            threading.Timer(3, done.set).start()
            waiting = threading.Thread(target=lambda: found.append(_answers(pool)))
            found: list[bool] = []
            waiting.start()
            done.wait(5)
        waiting.join(5)
        assert found == [True]
