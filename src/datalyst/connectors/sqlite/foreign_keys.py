import sqlite3
from collections.abc import Mapping

from datalyst.connectors.sqlite.relations import Relation
from datalyst.core.models import ForeignKey, TableKind

# "from" is a column of the table itself, "to" one of the table it refers to.
FOREIGN_KEYS_SQL = """
SELECT id, seq, "table", "from", "to" FROM pragma_foreign_key_list(?, 'main')
ORDER BY id DESC, seq
"""


def read_foreign_keys(
    conn: sqlite3.Connection, relation: Relation, by_name: Mapping[str, Relation]
) -> list[ForeignKey]:
    """``by_name`` has all relations, by their names in lower case. SQLite allows keys
    to tables and columns that don't exist: those are left out."""
    if relation.kind != TableKind.TABLE:
        return []
    foreign_keys = []
    for _, position, parent_name, column, parent_column in conn.execute(
        FOREIGN_KEYS_SQL, (relation.name,)
    ).fetchall():
        parent = by_name.get(parent_name.lower())
        if parent is None:
            continue
        if parent_column is None:
            parent_column = _primary_key_column(parent, position)
        foreign_key = _foreign_key(relation, column, parent, parent_column)
        if foreign_key:
            foreign_keys.append(foreign_key)
    return foreign_keys


def _primary_key_column(parent: Relation, position: int) -> str | None:
    """What "REFERENCES customers" means, which names no column."""
    primary_key = parent.primary_key
    return primary_key[position] if position < len(primary_key) else None


def _foreign_key(
    relation: Relation, column: str, parent: Relation, parent_column: str | None
) -> ForeignKey | None:
    """With the names as they were declared. None if a column doesn't exist."""
    if parent_column is None:
        return None
    own_spelling = relation.spelling_of(column)
    parent_spelling = parent.spelling_of(parent_column)
    if own_spelling is None or parent_spelling is None:
        return None
    return ForeignKey(
        column=own_spelling,
        references_table=parent.ref.qualified_name,
        references_column=parent_spelling,
    )
