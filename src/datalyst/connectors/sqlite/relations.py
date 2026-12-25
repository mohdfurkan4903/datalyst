"""The tables and views of a SQLite database, as they were declared."""

import hashlib
import sqlite3
from typing import NamedTuple

from datalyst.connectors.sqlite.errors import was_interrupted
from datalyst.core.models import TableKind, TableRef

SCHEMA = "main"

RELATIONS_SQL = """
SELECT l.name, l.type, COALESCE(m.sql, '') AS sql
FROM pragma_table_list AS l
JOIN sqlite_master AS m ON m.name = l.name AND m.type IN ('table', 'view')
WHERE l.schema = 'main' AND l.type IN ('table', 'view', 'virtual')
  AND l.name NOT LIKE 'sqlite\\_%' ESCAPE '\\'
ORDER BY l.name
"""

# hidden: 0 ordinary, 1 a virtual table's internal column, 2 and 3 generated.
COLUMNS_SQL = """
SELECT name, type, "notnull", pk FROM pragma_table_xinfo(?, 'main')
WHERE hidden <> 1 ORDER BY cid
"""


class DeclaredColumn(NamedTuple):
    name: str
    declared_type: str  # any words, or none
    is_required: bool
    key_position: int  # in the primary key, from 1; 0 if it is not part of it


class Relation(NamedTuple):
    """A table or a view."""

    name: str
    kind: TableKind
    sql: str
    columns: list[DeclaredColumn]

    @property
    def ref(self) -> TableRef:
        return TableRef(schema_name=SCHEMA, name=self.name)

    @property
    def primary_key(self) -> list[str]:
        key_columns = [column for column in self.columns if column.key_position]
        key_columns.sort(key=lambda column: (column.key_position, column.name))
        return [column.name for column in key_columns]

    def spelling_of(self, column_name: str) -> str | None:
        """The column's name as it was declared: SQLite ignores case in names."""
        spellings = {column.name.lower(): column.name for column in self.columns}
        return spellings.get(column_name.lower())


def read_relations(conn: sqlite3.Connection) -> list[Relation]:
    """All that have columns which can be read."""
    relations = []
    for name, kind, sql in conn.execute(RELATIONS_SQL).fetchall():
        columns = _read_columns(conn, name)
        if columns:
            table_kind = TableKind.VIEW if kind == "view" else TableKind.TABLE
            relations.append(Relation(name, table_kind, sql, columns))
    return relations


def fingerprint(relation: Relation, version: str) -> str:
    """Changes when the relation or the ``version`` does."""
    parts = [relation.sql, version]
    parts += [
        f"{column.name}:{column.declared_type}:{column.is_required}"
        f":{column.key_position}"
        for column in relation.columns
    ]
    return hashlib.md5("|".join(parts).encode(), usedforsecurity=False).hexdigest()


def _read_columns(conn: sqlite3.Connection, relation_name: str) -> list[DeclaredColumn]:
    try:
        rows = conn.execute(COLUMNS_SQL, (relation_name,)).fetchall()
    except sqlite3.OperationalError as e:
        if was_interrupted(e):
            raise
        return []  # a view over a dropped table, or a missing extension
    return [
        DeclaredColumn(name, declared_type or "", bool(is_required), key_position)
        for name, declared_type, is_required, key_position in rows
    ]
