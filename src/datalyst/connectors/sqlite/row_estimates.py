import sqlite3

from datalyst.connectors.sqlite.errors import was_interrupted
from datalyst.connectors.sqlite.profiling import identifier
from datalyst.connectors.sqlite.relations import Relation
from datalyst.core.models import TableKind

COUNT_ROWS_UP_TO = 100_000
SMALLEST_ROW_BYTES = 8
ROW_NUMBER_NAMES = ("rowid", "_rowid_", "oid")


def estimate_rows(conn: sqlite3.Connection, relation: Relation) -> int | None:
    """An exact count for small tables. SQLite keeps no counts, and counting a
    big table reads all of it, so there the highest row number is used."""
    if relation.kind != TableKind.TABLE:
        return None
    try:
        counted = _count_first_rows(conn, relation)
        if counted < COUNT_ROWS_UP_TO:
            return counted
        return _estimate_from_row_numbers(conn, relation, counted)
    except sqlite3.OperationalError as e:
        if was_interrupted(e):
            raise
        return None  # no row numbers (WITHOUT ROWID) or a table that can't be read


def _count_first_rows(conn: sqlite3.Connection, relation: Relation) -> int:
    return conn.execute(
        f"SELECT COUNT(*) FROM (SELECT 1 FROM {identifier(relation.ref)} LIMIT ?)",
        (COUNT_ROWS_UP_TO,),
    ).fetchone()[0]


def _estimate_from_row_numbers(
    conn: sqlite3.Connection, relation: Relation, counted: int
) -> int | None:
    """At least ``counted``. None if all names of the row number are taken."""
    row_number = _row_number_name(relation)
    if row_number is None:
        return None
    highest = conn.execute(
        f"SELECT MAX({row_number}) FROM {identifier(relation.ref)}"
    ).fetchone()[0]
    file_bytes = conn.execute(
        "SELECT page_count * page_size FROM pragma_page_count, pragma_page_size"
    ).fetchone()[0]
    if not isinstance(highest, int) or highest < counted:
        return counted
    # Row numbers can be far apart, so there may be fewer rows: what fits the file.
    most_that_fit = max(counted, file_bytes // SMALLEST_ROW_BYTES)
    return min(highest, most_that_fit)


def _row_number_name(relation: Relation) -> str | None:
    """A column of the same name hides the row number, which has three names."""
    taken = {column.name.lower() for column in relation.columns}
    return next((name for name in ROW_NUMBER_NAMES if name not in taken), None)
