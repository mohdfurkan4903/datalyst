"""What a connection to a SQLite file may not do.

A SQLite database is a file read by this process, so there is no server or
login to hold a query back. These limits do that instead, and they also cover
files made to attack the program that opens them.
"""

import sqlite3
import time

from datalyst.core.rows import MAX_CELL_BYTES

MAX_VALUE_BYTES = 10_000_000
MAX_PATTERN_BYTES = 1_000
STEPS_BETWEEN_TIME_CHECKS = 10_000  # of SQLite's virtual machine

FORBIDDEN_FUNCTIONS = frozenset(
    {"load_extension", "readfile", "writefile", "edit", "fts3_tokenizer"}
)
# ATTACH opens other files. Writing is stopped by mode=ro; these stop temporary
# objects as well. Plain writes can't be listed: R-tree tables prepare some
# statements that write even when they are only read.
FORBIDDEN_ACTIONS = frozenset(
    {
        sqlite3.SQLITE_ATTACH,
        sqlite3.SQLITE_DETACH,
        sqlite3.SQLITE_CREATE_VTABLE,
        sqlite3.SQLITE_CREATE_TEMP_INDEX,
        sqlite3.SQLITE_CREATE_TEMP_TABLE,
        sqlite3.SQLITE_CREATE_TEMP_TRIGGER,
        sqlite3.SQLITE_CREATE_TEMP_VIEW,
    }
)
# Full-text tables read it themselves.
PRAGMA_FOR_ALL = "data_version"


def restrict(
    conn: sqlite3.Connection, *, time_limit_seconds: float, allow_pragmas: bool
) -> None:
    _limit_time(conn, time_limit_seconds)
    conn.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, MAX_VALUE_BYTES)
    conn.setlimit(sqlite3.SQLITE_LIMIT_LIKE_PATTERN_LENGTH, MAX_PATTERN_BYTES)
    conn.setlimit(sqlite3.SQLITE_LIMIT_ATTACHED, 0)
    conn.setconfig(sqlite3.SQLITE_DBCONFIG_DEFENSIVE, True)
    # Views in the file can't call functions that have side effects.
    conn.setconfig(sqlite3.SQLITE_DBCONFIG_TRUSTED_SCHEMA, False)
    # Otherwise a misspelled "column" silently becomes the text 'column'.
    conn.setconfig(sqlite3.SQLITE_DBCONFIG_DQS_DML, False)
    conn.text_factory = _decode_text
    conn.execute("PRAGMA query_only = ON")
    conn.execute("PRAGMA cell_size_check = ON")
    conn.execute("PRAGMA mmap_size = 0")
    # WARNING: last, as it refuses the PRAGMAs above too.
    _refuse_forbidden_actions(conn, allow_pragmas)


def _limit_time(conn: sqlite3.Connection, seconds: float) -> None:
    deadline = time.monotonic() + seconds
    conn.set_progress_handler(
        lambda: time.monotonic() > deadline, STEPS_BETWEEN_TIME_CHECKS
    )


def _refuse_forbidden_actions(conn: sqlite3.Connection, allow_pragmas: bool) -> None:
    def is_forbidden(action: int, first: str | None, second: str | None) -> bool:
        if action == sqlite3.SQLITE_PRAGMA:
            return not allow_pragmas and first != PRAGMA_FOR_ALL
        if action == sqlite3.SQLITE_FUNCTION:
            return (second or "").lower() in FORBIDDEN_FUNCTIONS
        return action in FORBIDDEN_ACTIONS

    def authorize(
        action: int, first: str | None, second: str | None, *_: object
    ) -> int:
        if is_forbidden(action, first, second):
            return sqlite3.SQLITE_DENY
        return sqlite3.SQLITE_OK

    conn.set_authorizer(authorize)


def _decode_text(value: bytes) -> str:
    # SQLite doesn't check that text is valid, so one bad cell can't fail a query.
    # Of a long one only what can be shown, and a bit more to tell that it was cut.
    return value[: MAX_CELL_BYTES + 4].decode("utf-8", "replace")
