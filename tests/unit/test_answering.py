"""An address where nothing answers, or something else does: each database says
so within its connection limit, and never crashes or waits for ever."""

import contextlib
import socket
import threading
import time

import pytest

from datalyst.connectors.answering import within
from datalyst.connectors.clickhouse import ClickHouseDataSource
from datalyst.connectors.mongodb import MongoDataSource
from datalyst.connectors.mysql import MySQLDataSource
from datalyst.connectors.oracle import OracleDataSource
from datalyst.connectors.postgres import PostgresDataSource
from datalyst.connectors.sqlserver import SqlServerDataSource
from datalyst.core.exceptions import QueryExecutionError

SOURCES = {
    "postgresql": PostgresDataSource,
    "mysql": MySQLDataSource,
    "mssql": SqlServerDataSource,
    "oracle": OracleDataSource,
    "clickhouse": ClickHouseDataSource,
    "mongodb": MongoDataSource,
}
SPEAKS = {
    "silent": b"",
    "ssh": b"SSH-2.0-OpenSSH_9.6\r\n",
    "mysql": b"J\x00\x00\x00\n8.0.36\x00" + b"\x01" * 64,
    "web": b"HTTP/1.1 400 Bad Request\r\nContent-Length: 0\r\n\r\n",
    "binary": bytes(range(256)) * 4,
}


@contextlib.contextmanager
def server(greeting: bytes):
    """Accepts, says its greeting, and then nothing more."""
    listener = socket.create_server(("127.0.0.1", 0))
    accepted = []

    def run():
        with contextlib.suppress(OSError):
            while True:
                conn, _ = listener.accept()
                accepted.append(conn)
                if greeting:
                    conn.sendall(greeting)

    threading.Thread(target=run, daemon=True).start()
    try:
        yield listener.getsockname()[1]
    finally:
        listener.close()
        for conn in accepted:
            conn.close()


@pytest.mark.parametrize("speaks", SPEAKS)
@pytest.mark.parametrize("kind", SOURCES)
def test_a_server_of_another_kind(kind, speaks):
    with server(SPEAKS[speaks]) as port:
        source = SOURCES[kind](
            f"{kind}://ann:secret@127.0.0.1:{port}/shop", connect_timeout_seconds=1
        )
        started = time.monotonic()
        with pytest.raises(QueryExecutionError) as error:
            source.check()
        assert time.monotonic() - started < 6
        source.close()
    message = str(error.value)
    assert "interrupted" not in message  # not a slow query: nothing was asked
    assert "secret" not in message


def test_a_connection_made_too_late_is_closed():
    closed = threading.Event()
    go = threading.Event()

    def connect():
        go.wait(5)
        return "connection"

    with pytest.raises(TimeoutError):
        within(0.05, connect, lambda made: closed.set())
    go.set()
    assert closed.wait(5)
    assert within(5, lambda: "quick", lambda made: None) == "quick"
