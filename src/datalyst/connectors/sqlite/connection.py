"""Opening a SQLite file so that nothing can be changed or escaped."""

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import quote

from datalyst.connectors.sqlite.errors import explain_error
from datalyst.connectors.sqlite.restrictions import restrict
from datalyst.core.exceptions import QueryExecutionError

FILE_START = b"SQLite format 3\x00"
READ_VERSION_POSITION = 19  # in the file's header
WAL_READ_VERSION = 2
BUSY_SECONDS = 5.0


@contextmanager
def connect(
    path: Path, *, seconds: float, unchanging: bool = False, trusted: bool = False
) -> Iterator[sqlite3.Connection]:
    """A read-only connection for one piece of work, stopped after ``seconds``.

    Opening is cheap, and a fresh connection always sees the file that is there
    now, even after it was replaced. ``unchanging`` is for files only Datalyst
    holds. ``trusted`` lets our own schema queries use PRAGMA."""
    check_file(path)
    reads_unlocked = not unchanging and _needs_unlocked_read(path)
    state_before = _file_state(path) if reads_unlocked else None
    conn = _open(path, immutable=unchanging or reads_unlocked)
    try:
        restrict(conn, time_limit_seconds=seconds, allow_pragmas=trusted)
        yield conn
    except sqlite3.Error as e:
        raise QueryExecutionError(explain_error(e, seconds)) from e
    except UnicodeError as e:  # damage in a name, or in SQLite's own message
        raise QueryExecutionError(
            "The database file is damaged: it has names that can't be read."
        ) from e
    finally:
        conn.close()
    if reads_unlocked and _file_state(path) != state_before:
        raise QueryExecutionError(
            "The database was changed while it was being read. Try again."
        )


def check_file(path: Path) -> None:
    try:
        with path.open("rb") as file:
            start = file.read(len(FILE_START))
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
    if start != FILE_START:
        raise QueryExecutionError(
            f"'{path.name}' is not a SQLite 3 database, or it is encrypted."
        )


def is_wal(path: Path) -> bool:
    """Whether programs write to the database in WAL mode: first to a file next to
    it, the write-ahead log."""
    try:
        with path.open("rb") as file:
            header = file.read(READ_VERSION_POSITION + 1)
    except OSError:
        return False
    return header[READ_VERSION_POSITION:] == bytes([WAL_READ_VERSION])


def _open(path: Path, *, immutable: bool) -> sqlite3.Connection:
    """``immutable`` reads without locks, as if no one could write to the file."""
    address = f"file:{quote(str(path))}?mode=ro"
    if immutable:
        address += "&immutable=1"
    try:
        return sqlite3.connect(
            address, uri=True, timeout=BUSY_SECONDS, isolation_level=None
        )
    except sqlite3.Error as e:
        check_file(path)  # it may be gone since it was last looked at
        raise QueryExecutionError(explain_error(e, BUSY_SECONDS)) from e


def _needs_unlocked_read(path: Path) -> bool:
    """A database in WAL mode needs a helper file next to it, which can't be made
    in a read-only folder. When nobody has the database open (no WAL content),
    the file itself is complete and can be read without it."""
    if not is_wal(path) or _wal_size(path):
        return False
    conn = _open(path, immutable=False)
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


def _file_state(path: Path) -> tuple[int, int, int, int] | None:
    try:
        stat = path.stat()
    except OSError:
        return None  # removed while it was read
    return stat.st_ino, stat.st_mtime_ns, stat.st_size, _wal_size(path)
