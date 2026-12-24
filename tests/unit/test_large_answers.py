"""One answer can't fill the memory: what each connector does while it reads."""

import sqlite3

import pytest

from datalyst.connectors.clickhouse.limits import one_answer
from datalyst.connectors.mysql.row_limit import RowLimitConnection
from datalyst.connectors.sqlite import SQLiteDataSource
from datalyst.connectors.sqlserver import long_values
from datalyst.core.exceptions import AnswerTooLargeError
from datalyst.core.rows import CUT, MAX_CELL_CHARS, MAX_READ_BYTES

# --- MySQL: a row is refused while it arrives -------------------------------


class _Arriving:
    """The part of a MySQL connection that hands over bytes."""

    def __init__(self):
        self.read = 0

    def __call__(self, connection, size):
        self.read += size
        return b"x"


@pytest.fixture
def mysql(monkeypatch):
    import pymysql

    arriving = _Arriving()
    monkeypatch.setattr(
        pymysql.Connection, "_read_bytes", lambda self, size: arriving(self, size)
    )
    connection = RowLimitConnection.__new__(RowLimitConnection)
    connection._sock = None  # nothing to close
    return connection, arriving


def test_a_mysql_row_is_refused_before_it_is_read_whole(mysql):
    connection, arriving = mysql
    piece = 16_000_000
    with connection.refusing_large_rows():
        connection._read_bytes(piece)
        connection._read_bytes(piece)
        with pytest.raises(AnswerTooLargeError):
            connection._read_bytes(piece)
    assert arriving.read <= MAX_READ_BYTES


def test_other_mysql_reads_have_no_limit(mysql):
    connection, arriving = mysql
    connection._read_bytes(2 * MAX_READ_BYTES)
    assert arriving.read == 2 * MAX_READ_BYTES


# --- ClickHouse: reading stops ----------------------------------------------


def test_clickhouse_stops_reading_an_answer_that_is_too_large():
    read = []

    def pieces():
        for _ in range(100):
            read.append(1)
            yield b"x" * 10

    with pytest.raises(AnswerTooLargeError), one_answer(25) as answer:
        list(answer.checked(answer.pieces(pieces())))
    assert len(read) == 3


def test_clickhouse_does_not_read_what_is_left_of_a_finished_answer():
    left = iter([b"a", b"b", b"c"])
    with one_answer(None) as answer:
        pieces = answer.pieces(left)
        assert next(pieces) == b"a"
        answer.finish()
        assert list(pieces) == []
    assert list(left) == [b"c"]


def test_other_clickhouse_errors_stay_what_they_are():
    with pytest.raises(ValueError, match="broken"), one_answer(25) as answer:

        def rows():
            yield 1
            raise ValueError("broken")

        list(answer.checked(rows()))


# --- SQL Server: only the start of a long value is kept ----------------------


class _Packets:
    """A long value as SQL Server sends it: pieces, each after its size, then 0."""

    def __init__(self, *pieces: bytes):
        self.pieces = list(pieces)
        self.current = b""

    def get_uint8(self):
        return sum(map(len, self.pieces))

    def get_uint(self):
        self.current = self.pieces.pop(0) if self.pieces else b""
        return len(self.current)

    def recv(self, size):
        piece, self.current = self.current[:size], self.current[size:]
        return piece


def test_a_long_sql_server_value_is_read_past_but_not_kept(monkeypatch):
    monkeypatch.setattr(long_values, "MOST_BYTES", 6)
    packets = _Packets(b"abcd", b"efgh", b"ijkl")
    assert b"".join(long_values._chunks(long_values.PlpReader(packets))) == b"abcdef"
    assert packets.pieces == []  # the next value is where the driver expects it


def test_a_sql_server_value_is_not_cut_inside_a_character(monkeypatch):
    monkeypatch.setattr(long_values, "MOST_BYTES", 6)
    text = "ab😀".encode("utf-16-le")
    kept = b"".join(long_values._chunks(long_values.PlpReader(_Packets(text))))
    assert kept.decode("utf-16-le") == "ab"


# --- files on this computer ---------------------------------------------------


def test_long_sqlite_values_are_cut_and_reported(tmp_path):
    path = tmp_path / "long.db"
    with sqlite3.connect(path) as conn:
        conn.execute("CREATE TABLE notes (id INTEGER, body TEXT, raw BLOB)")
        conn.execute(
            "INSERT INTO notes VALUES (1, ?, ?)", ("é" * 1_000_000, b"r" * 1_000_000)
        )
    conn.close()
    source = SQLiteDataSource(path, max_rows=10)

    result = source.execute("SELECT id, body, raw FROM notes")
    assert result.rows[0][:2] == [1, "é" * MAX_CELL_CHARS + CUT]
    assert result.rows[0][2] == b"r" * MAX_CELL_CHARS
    assert result.truncated and not result.more_rows
    assert not source.execute("SELECT id FROM notes").truncated
