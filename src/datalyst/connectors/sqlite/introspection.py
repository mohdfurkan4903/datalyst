import hashlib
import re
import sqlite3
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field

from datalyst.connectors.sqlite.profiling import identifier, quote
from datalyst.core.models import Column, ForeignKey, Table, TableKind, TableRef

SCHEMA = "main"
COUNT_ROWS_UP_TO = 100_000
TYPE_SAMPLE_ROWS = 200
UNKNOWN_TYPE = "ANY"

# SQLite takes any word as a type. These are the ones that say what is stored.
_INTEGER = re.compile(r"INT", re.IGNORECASE)
_TEXT = re.compile(r"CHAR|CLOB|TEXT", re.IGNORECASE)
_AS_DECLARED = re.compile(
    r"^(REAL|DOUBLE|FLOAT|NUMERIC|DECIMAL|MONEY|BOOLEAN|JSON|BLOB)\b", re.IGNORECASE
)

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

FOREIGN_KEYS_SQL = """
SELECT id, seq, "table", "from", "to" FROM pragma_foreign_key_list(?, 'main')
ORDER BY id DESC, seq
"""


@dataclass
class Relation:
    name: str
    kind: TableKind
    sql: str
    columns: list[tuple[str, str, bool, int]] = field(default_factory=list)

    @property
    def ref(self) -> TableRef:
        return TableRef(schema_name=SCHEMA, name=self.name)

    @property
    def primary_key(self) -> list[str]:
        keyed = sorted((pk, name) for name, _, _, pk in self.columns if pk)
        return [name for _, name in keyed]


def read_relations(conn: sqlite3.Connection) -> list[Relation]:
    relations = []
    for name, kind, sql in conn.execute(RELATIONS_SQL).fetchall():
        relation = Relation(
            name, TableKind.VIEW if kind == "view" else TableKind.TABLE, sql
        )
        try:
            rows = conn.execute(COLUMNS_SQL, (name,)).fetchall()
        except sqlite3.OperationalError as e:
            if str(e) == "interrupted":
                raise
            continue  # a view over a dropped table, or a missing extension
        relation.columns = [(n, t or "", bool(nn), pk) for n, t, nn, pk in rows]
        if relation.columns:
            relations.append(relation)
    return relations


def fingerprint(relation: Relation, version: str = "") -> str:
    parts = [relation.sql, version]
    parts += [f"{n}:{t}:{nn}:{pk}" for n, t, nn, pk in relation.columns]
    return hashlib.md5("|".join(parts).encode(), usedforsecurity=False).hexdigest()


def estimate_rows(conn: sqlite3.Connection, relation: Relation) -> int | None:
    """An exact count for small tables. SQLite keeps no counts, and counting a
    big table reads all of it, so there the highest row number is used."""
    if relation.kind != TableKind.TABLE:
        return None
    source = identifier(relation.ref)
    try:
        counted = conn.execute(
            f"SELECT COUNT(*) FROM (SELECT 1 FROM {source} LIMIT ?)",
            (COUNT_ROWS_UP_TO,),
        ).fetchone()[0]
        if counted < COUNT_ROWS_UP_TO:
            return counted
        taken = {name.lower() for name, _, _, _ in relation.columns}
        alias = next(a for a in ("rowid", "_rowid_", "oid") if a not in taken)
        highest = conn.execute(f"SELECT MAX({alias}) FROM {source}").fetchone()[0]
        size = conn.execute(
            "SELECT page_count * page_size FROM pragma_page_count, pragma_page_size"
        ).fetchone()[0]
    except (sqlite3.OperationalError, StopIteration) as e:
        if str(e) == "interrupted":
            raise
        return None  # no row numbers (WITHOUT ROWID) or a table that can't be read
    if not isinstance(highest, int) or highest < counted:
        return counted
    # Row numbers can be far apart; a row takes at least a few bytes.
    return min(highest, max(counted, size // 8))


def build_tables(
    conn: sqlite3.Connection, relations: Iterable[Relation], names: set[str] | None
) -> list[Table]:
    relations = list(relations)
    # SQLite ignores case in names; the catalog keeps the spelling of the table.
    by_name = {r.name.lower(): r for r in relations}
    tables = []
    for relation in relations:
        if names is not None and relation.name not in names:
            continue
        types = _value_types(conn, relation)
        tables.append(
            Table(
                schema_name=SCHEMA,
                name=relation.name,
                kind=relation.kind,
                row_estimate=estimate_rows(conn, relation),
                columns=[
                    Column(
                        name=name,
                        data_type=known_type(declared)
                        or types.get(name)
                        or declared
                        or UNKNOWN_TYPE,
                        nullable=not required and not pk,
                    )
                    for name, declared, required, pk in relation.columns
                ],
                primary_key=relation.primary_key,
                foreign_keys=_foreign_keys(conn, relation, by_name),
            )
        )
    return tables


def _foreign_keys(
    conn: sqlite3.Connection, relation: Relation, by_name: dict[str, Relation]
) -> list[ForeignKey]:
    if relation.kind != TableKind.TABLE:
        return []
    own = {name.lower(): name for name, _, _, _ in relation.columns}
    keys = []
    for _, position, table, column, target in conn.execute(
        FOREIGN_KEYS_SQL, (relation.name,)
    ).fetchall():
        parent = by_name.get(table.lower())
        if parent is None:
            continue  # SQLite allows a key to a table that doesn't exist
        if target is None:  # "REFERENCES customers" means its primary key
            if position >= len(parent.primary_key):
                continue
            target = parent.primary_key[position]
        spelled = {name.lower(): name for name, _, _, _ in parent.columns}
        if column.lower() not in own or target.lower() not in spelled:
            continue
        keys.append(
            ForeignKey(
                column=own[column.lower()],
                references_table=parent.ref.qualified_name,
                references_column=spelled[target.lower()],
            )
        )
    return keys


def known_type(declared: str) -> str | None:
    """The type when the declaration settles it. DATE and DATETIME don't: SQLite
    has no date type, so the column may hold text, seconds or Julian days."""
    if _INTEGER.search(declared):
        return "INTEGER"
    if _TEXT.search(declared):
        return "TEXT"
    return declared if _AS_DECLARED.match(declared) else None


def _value_types(conn: sqlite3.Connection, relation: Relation) -> dict[str, str]:
    """What the other columns, and untyped ones (common in views), really hold."""
    untyped = [
        name for name, declared, _, _ in relation.columns if not known_type(declared)
    ]
    if not untyped:
        return {}
    wanted = ", ".join(f"typeof({quote(name)})" for name in untyped)
    try:
        rows = conn.execute(
            f"SELECT {wanted} FROM {identifier(relation.ref)} LIMIT ?",
            (TYPE_SAMPLE_ROWS,),
        ).fetchall()
    except sqlite3.OperationalError as e:
        if str(e) == "interrupted":
            raise
        return {}
    found = {}
    for position, name in enumerate(untyped):
        kinds = Counter(row[position] for row in rows if row[position] != "null")
        if kinds:
            found[name] = kinds.most_common(1)[0][0].upper()
    return found
