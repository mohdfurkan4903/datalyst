"""What the columns of a table hold: SQLite lets any column hold any value."""

import re
import sqlite3
from collections import Counter

from datalyst.connectors.sqlite.errors import was_interrupted
from datalyst.connectors.sqlite.profiling import identifier, quote
from datalyst.connectors.sqlite.relations import Relation

TYPE_SAMPLE_ROWS = 200
UNKNOWN_TYPE = "ANY"

# SQLite takes any word as a type. These are the ones that say what is stored.
_INTEGER = re.compile(r"INT", re.IGNORECASE)
_TEXT = re.compile(r"CHAR|CLOB|TEXT", re.IGNORECASE)
_AS_DECLARED = re.compile(
    r"^(REAL|DOUBLE|FLOAT|NUMERIC|DECIMAL|MONEY|BOOLEAN|JSON|BLOB)\b", re.IGNORECASE
)


def read_column_types(conn: sqlite3.Connection, relation: Relation) -> list[str]:
    """The type of each column, in their order: the declared one if that settles it,
    else that of most values (untyped columns are common in views)."""
    unsettled = [
        column.name
        for column in relation.columns
        if not _settled_type(column.declared_type)
    ]
    stored = _read_stored_types(conn, relation, unsettled) if unsettled else {}
    return [
        _settled_type(column.declared_type)
        or stored.get(column.name)
        or column.declared_type
        or UNKNOWN_TYPE
        for column in relation.columns
    ]


def _settled_type(declared_type: str) -> str | None:
    """The type when the declaration settles it. DATE and DATETIME don't: SQLite
    has no date type, so the column may hold text, seconds or Julian days."""
    if _INTEGER.search(declared_type):
        return "INTEGER"
    if _TEXT.search(declared_type):
        return "TEXT"
    return declared_type if _AS_DECLARED.match(declared_type) else None


def _read_stored_types(
    conn: sqlite3.Connection, relation: Relation, column_names: list[str]
) -> dict[str, str]:
    """The most common type of the first values, for columns that have any."""
    selected = ", ".join(f"typeof({quote(name)})" for name in column_names)
    try:
        rows = conn.execute(
            f"SELECT {selected} FROM {identifier(relation.ref)} LIMIT ?",
            (TYPE_SAMPLE_ROWS,),
        ).fetchall()
    except sqlite3.OperationalError as e:
        if was_interrupted(e):
            raise
        return {}
    stored = {}
    for position, name in enumerate(column_names):
        counts = Counter(row[position] for row in rows if row[position] != "null")
        if counts:
            [(most_common, _)] = counts.most_common(1)
            stored[name] = most_common.upper()
    return stored
