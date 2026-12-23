"""Opening a SQLite file so that nothing can be changed or escaped.

A SQLite database is a file read by this process, so there is no server or
login to hold a query back. These limits do that instead, and they also cover
files made to attack the program that opens them.
"""

import sqlite3
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import quote

from datalyst.core.exceptions import QueryExecutionError
from datalyst.core.rows import MAX_CELL_BYTES

MAGIC = b"SQLite format 3\x00"
WAL_VERSION = 2
BUSY_SECONDS = 5.0
MAX_VALUE_BYTES = 10_000_000
MAX_PATTERN_BYTES = 1_000
CHECK_EVERY = 10_000  # virtual machine steps between looks at the clock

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


@contextmanager
def connect(
    path: Path, *, seconds: float, unchanging: bool = False, trusted: bool = False
) -> Iterator[sqlite3.Connection]:
    """A read-only connection for one piece of work, stopped after ``seconds``.

    Opening is cheap, and a fresh connection always sees the file that is there
    now, even after it was replaced. ``unchanging`` is for files only Datalyst
    holds. ``trusted`` lets our own schema queries use PRAGMA."""
    check_file(path)
    before = None
    if not unchanging and _needs_unlocked_read(path):
        unchanging, before = True, _state(path)
    conn = sqlite3.connect(
        _uri(path, unchanging), uri=True, timeout=BUSY_SECONDS, isolation_level=None
    )
    try:
        _restrict(conn, seconds, trusted)
        yield conn
    except sqlite3.Error as e:
        raise QueryExecutionError(explain(e, seconds)) from e
    except UnicodeError as e:  # damage in a name, or in SQLite's own message
        raise QueryExecutionError(
            "The database file is damaged: it has names that can't be read."
        ) from e
    finally:
        conn.close()
    if before is not None and _state(path) != before:
        raise QueryExecutionError(
            "The database was changed while it was being read. Try again."
        )


def check_file(path: Path) -> None:
    try:
        with path.open("rb") as f:
            head = f.read(len(MAGIC))
    except FileNotFoundError:
        raise QueryExecutionError(
            f"There is no file '{path.name}' in that place on the server."
        ) from None
    except IsADirectoryError:
        raise QueryExecutionError(f"'{path.name}' is a folder.") from None
    except OSError as e:
        raise QueryExecutionError(
            f"The server can't read '{path.name}': {e.strerror or e}."
        ) from e
    if head != MAGIC:
        raise QueryExecutionError(
            f"'{path.name}' is not a SQLite 3 database, or it is encrypted."
        )


def explain(error: sqlite3.Error, seconds: float) -> str:
    text = " ".join(str(error).split())
    lowered = text.lower()
    if lowered == "interrupted":
        return f"The query ran longer than {seconds:g} seconds and was stopped."
    # Worded like the other databases: the agent then looks for a changed schema.
    for start, noun in (
        ("no such table: ", "Relation"),
        ("no such column: ", "Column"),
    ):
        if lowered.startswith(start):
            # A quoted name comes back with quotes and advice after it.
            name = text[len(start) :].split(" - should ")[0].strip('"')
            return f'{noun} "{name}" does not exist.'
    if "database is locked" in lowered:
        return "Another program is writing to the database. Try again in a moment."
    if "malformed" in lowered:
        return f"The database file is damaged: {text}."
    if "not authorized" in lowered or "prohibited" in lowered:
        return f"This query uses something that is not allowed here: {text}."
    if "too big" in lowered:
        return "A value in this query is too large."
    if "unable to open" in lowered or "readonly database" in lowered:
        return (
            "The database can't be read right now: another program left unfinished "
            "changes next to it. Open and close it with that program, or let "
            "Datalyst write to its folder."
        )
    return text[:1].upper() + text[1:] if text else "The query failed."


def _restrict(conn: sqlite3.Connection, seconds: float, trusted: bool) -> None:
    deadline = time.monotonic() + seconds
    conn.set_progress_handler(lambda: time.monotonic() > deadline, CHECK_EVERY)
    conn.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, MAX_VALUE_BYTES)
    conn.setlimit(sqlite3.SQLITE_LIMIT_LIKE_PATTERN_LENGTH, MAX_PATTERN_BYTES)
    conn.setlimit(sqlite3.SQLITE_LIMIT_ATTACHED, 0)
    conn.setconfig(sqlite3.SQLITE_DBCONFIG_DEFENSIVE, True)
    # Views in the file can't call functions that have side effects.
    conn.setconfig(sqlite3.SQLITE_DBCONFIG_TRUSTED_SCHEMA, False)
    # Otherwise a misspelled "column" silently becomes the text 'column'.
    conn.setconfig(sqlite3.SQLITE_DBCONFIG_DQS_DML, False)
    conn.text_factory = _text
    conn.execute("PRAGMA query_only = ON")
    conn.execute("PRAGMA cell_size_check = ON")
    conn.execute("PRAGMA mmap_size = 0")

    def allow(action: int, first: str | None, second: str | None, *_: object) -> int:
        if action in FORBIDDEN_ACTIONS:
            return sqlite3.SQLITE_DENY
        # Full-text tables read data_version themselves.
        if action == sqlite3.SQLITE_PRAGMA and not trusted and first != "data_version":
            return sqlite3.SQLITE_DENY
        if (
            action == sqlite3.SQLITE_FUNCTION
            and (second or "").lower() in FORBIDDEN_FUNCTIONS
        ):
            return sqlite3.SQLITE_DENY
        return sqlite3.SQLITE_OK

    conn.set_authorizer(allow)


def _text(value: bytes) -> str:
    # SQLite doesn't check that text is valid, so one bad cell can't fail a query.
    # Of a long one only what can be shown, and a bit more to tell that it was cut.
    return value[: MAX_CELL_BYTES + 4].decode("utf-8", "replace")


def _uri(path: Path, unchanging: bool) -> str:
    return f"file:{quote(str(path))}?mode=ro" + ("&immutable=1" if unchanging else "")


def is_wal(path: Path) -> bool:
    try:
        with path.open("rb") as f:
            header = f.read(20)
    except OSError:
        return False
    return len(header) == 20 and header[19] == WAL_VERSION


def _needs_unlocked_read(path: Path) -> bool:
    """A database in WAL mode needs a helper file next to it, which can't be made
    in a read-only folder. When nobody has the database open (no WAL content),
    the file itself is complete and can be read without it."""
    if not is_wal(path) or _wal_size(path):
        return False
    conn = sqlite3.connect(_uri(path, False), uri=True, timeout=BUSY_SECONDS)
    try:
        conn.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchone()
    except sqlite3.OperationalError as e:
        return "unable to open" in str(e) or "readonly" in str(e)
    except (sqlite3.Error, UnicodeError):
        return False  # the real connection reports it
    finally:
        conn.close()
    return False


def _wal_size(path: Path) -> int:
    try:
        return path.with_name(f"{path.name}-wal").stat().st_size
    except OSError:
        return 0


def _state(path: Path) -> tuple[int, int, int, int]:
    stat = path.stat()
    return stat.st_ino, stat.st_mtime_ns, stat.st_size, _wal_size(path)
