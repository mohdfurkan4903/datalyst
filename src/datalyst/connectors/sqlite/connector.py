import sqlite3
import time
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path

from datalyst.connectors.sqlite.connection import connect
from datalyst.connectors.sqlite.introspection import read_fingerprints, read_tables
from datalyst.connectors.sqlite.profiling import (
    containment_sql,
    sample_rows_sql,
    top_values_sql,
)
from datalyst.connectors.sqlite.relations import SCHEMA, Relation, read_relations
from datalyst.connectors.sqlite.row_estimates import estimate_rows
from datalyst.connectors.sqlite.validator import SQLiteQueryValidator
from datalyst.core.exceptions import QueryExecutionError
from datalyst.core.interfaces import DataSource, QueryValidator
from datalyst.core.models import (
    ColumnRef,
    ColumnStats,
    Containment,
    DataSchema,
    QueryResult,
    Table,
    TableFingerprint,
    TableRef,
    ValueCount,
)
from datalyst.core.rows import take_rows

SCANNED_ROWS_PER_VALUE = 20  # to find enough different ones


class SQLiteDataSource(DataSource):
    """A SQLite 3 database file: one on the server that other programs may be
    writing to, or an uploaded copy, which never changes (``unchanging``)."""

    dialect = "SQLite"
    query_language = "SQL"
    sql_dialect = "sqlite"
    default_schema = SCHEMA
    text_date_function = (
        "date(column) or strftime('%Y-%m', column) if the text is like YYYY-MM-DD "
        "(SQLite reads no other order; for DD/MM/YYYY first build it: "
        "substr(column, 7, 4) || '-' || substr(column, 4, 2) || '-' || "
        "substr(column, 1, 2))"
    )
    query_guide = (
        "- Whole numbers lose their decimals in a division: 1 / 3 is 0. Multiply by "
        "1.0 first: 1.0 * a / b."
    )

    def __init__(
        self,
        path: Path,
        *,
        unchanging: bool = False,
        timeout_seconds: float = 30,
        max_rows: int = 1000,
        validator: QueryValidator | None = None,
    ) -> None:
        self.path = Path(path)
        self._unchanging = unchanging
        self._timeout = timeout_seconds
        self._max_rows = max_rows
        self._validator = validator or SQLiteQueryValidator()

    def validate(self, query: str) -> str:
        return self._validator.validate(query)

    def check(self) -> None:
        with self._open("open the database") as conn:
            conn.execute("SELECT COUNT(*) FROM sqlite_master").fetchone()

    def inspect(self) -> tuple[str, int]:
        """Reads all of a new file. "ok" or what is wrong, and how many tables."""
        with self._open(trusted=True) as conn:
            state = conn.execute("PRAGMA quick_check(1)").fetchone()[0]
            if state != "ok":
                return state, 0
            return state, len(read_relations(conn))

    def execute(self, query: str) -> QueryResult:
        start = time.perf_counter()
        with self._open() as conn:
            cursor = conn.execute(query)
            columns = _column_names(cursor)
            taken = take_rows(cursor, self._max_rows)
        return taken.result(columns, start)

    def get_schema(self) -> DataSchema:
        return DataSchema(tables=self.describe_tables())

    def fingerprints(self) -> list[TableFingerprint]:
        # An upload is replaced as a whole, so all of it is then read again.
        version = str(self._modified_at()) if self._unchanging else ""
        with self._open("read the tables", trusted=True) as conn:
            return read_fingerprints(conn, version)

    def describe_tables(self, tables: Sequence[TableRef] | None = None) -> list[Table]:
        if tables is not None and not tables:
            return []
        wanted_names = None if tables is None else {table.name for table in tables}
        with self._open("read the tables", trusted=True) as conn:
            return read_tables(conn, wanted_names)

    def column_stats(self, table: TableRef) -> list[ColumnStats]:
        return []  # SQLite keeps none: profiles come from the sampled rows

    def sample_rows(self, table: TableRef, limit: int = 100) -> QueryResult:
        start = time.perf_counter()
        with self._open(f"sample {table.name}", trusted=True) as conn:
            relation = _find_relation(conn, table.name)
            query, params = sample_rows_sql(
                table, relation.kind, estimate_rows(conn, relation), limit
            )
            cursor = conn.execute(query, params)
            columns = _column_names(cursor)
            rows = [list(row) for row in cursor]
        return QueryResult(
            columns=columns,
            rows=rows,
            row_count=len(rows),
            elapsed_ms=round((time.perf_counter() - start) * 1000, 2),
        )

    def top_values(
        self, column: ColumnRef, limit: int = 50, scan_rows: int = 10_000
    ) -> list[ValueCount]:
        query, params = top_values_sql(column, scan_rows, limit)
        with self._open(f"read values of {column.qualified_name}") as conn:
            rows = conn.execute(query, params).fetchall()
        return [ValueCount(value=value, count=count) for value, count in rows]

    def containment(
        self, child: ColumnRef, parent: ColumnRef, sample_size: int = 1000
    ) -> Containment:
        query, params = containment_sql(
            child, parent, sample_size * SCANNED_ROWS_PER_VALUE, sample_size
        )
        action = f"compare {child.qualified_name} with {parent.qualified_name}"
        with self._open(action) as conn:
            sampled, matched = conn.execute(query, params).fetchone()
        return Containment(sampled=sampled, matched=matched)

    @contextmanager
    def _open(
        self, action: str | None = None, *, trusted: bool = False
    ) -> Iterator[sqlite3.Connection]:
        try:
            with connect(
                self.path,
                seconds=self._timeout,
                unchanging=self._unchanging,
                trusted=trusted,
            ) as conn:
                yield conn
        except QueryExecutionError as e:
            if action is None:
                raise
            raise QueryExecutionError(f"Could not {action}: {e}") from e

    def _modified_at(self) -> int:
        try:
            return self.path.stat().st_mtime_ns
        except OSError:
            return 0


def _find_relation(conn: sqlite3.Connection, name: str) -> Relation:
    for relation in read_relations(conn):
        if relation.name == name:
            return relation
    raise QueryExecutionError(f"Table {name} does not exist.")


def _column_names(cursor: sqlite3.Cursor) -> list[str]:
    return [column[0] for column in cursor.description or []]
