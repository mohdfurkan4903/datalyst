import time

import oracledb

from datalyst.connectors.oracle.catalog_sql import COLUMN_TYPE_SQL, RELATION_INFO_SQL
from datalyst.connectors.oracle.connection import OracleConnection
from datalyst.connectors.oracle.errors import ERRORS
from datalyst.connectors.oracle.profiling import (
    containment_sql,
    head_sql,
    is_big_table,
    sample_rows_sql,
    top_values_sql,
)
from datalyst.connectors.oracle.query_runner import Answer
from datalyst.connectors.oracle.reader import OracleReader
from datalyst.core.exceptions import QueryExecutionError
from datalyst.core.models import (
    ColumnRef,
    Containment,
    QueryResult,
    TableRef,
    ValueCount,
)

# How many times bigger a part of the table is read when the first gives too few rows.
SAMPLE_SIZES = (1, 10, 100)
# Rows read for each different value that containment compares.
ROWS_PER_COMPARED_VALUE = 20


class OracleSamples:
    """Looks at some of a table's data, never all of a big one."""

    def __init__(self, connection: OracleConnection, reader: OracleReader) -> None:
        self._connection = connection
        self._reader = reader

    def sample_rows(self, table: TableRef, limit: int) -> QueryResult:
        relations = self._reader.fetch(
            RELATION_INFO_SQL,
            {"s": table.schema_name, "t": table.name},
            f"find {table.qualified_name}",
        )
        if not relations:
            raise QueryExecutionError(f"Table {table.qualified_name} does not exist.")
        start = time.perf_counter()
        answer = None
        if relations[0]["table_type"] == "TABLE":
            row_estimate = relations[0]["row_estimate"]
            answer = self._scattered_rows(table, row_estimate, limit)
        if answer is None or not answer.taken.rows:
            answer = self._first_rows(table, limit)
        return QueryResult(
            columns=answer.columns,
            rows=answer.taken.rows,
            row_count=len(answer.taken.rows),
            elapsed_ms=round((time.perf_counter() - start) * 1000, 2),
        )

    def top_values(
        self, column: ColumnRef, limit: int, scan_rows: int
    ) -> list[ValueCount]:
        action = f"read values of {column.qualified_name}"
        table = column.table
        types = self._reader.fetch(
            COLUMN_TYPE_SQL,
            {"s": table.schema_name, "t": table.name, "c": column.column},
            action,
        )
        data_type = types[0]["data_type"] if types else ""
        rows = self._reader.fetch(
            top_values_sql(column, data_type, scan_rows, limit), None, action
        )
        return [ValueCount(value=row["value"], count=int(row["count"])) for row in rows]

    def containment(
        self, child: ColumnRef, parent: ColumnRef, sample_size: int
    ) -> Containment:
        scan_rows = sample_size * ROWS_PER_COMPARED_VALUE
        [row] = self._reader.fetch(
            containment_sql(child, parent, scan_rows, sample_size),
            None,
            f"compare {child.qualified_name} with {parent.qualified_name}",
        )
        return Containment(sampled=int(row["sampled"]), matched=int(row["matched"]))

    def _scattered_rows(
        self, table: TableRef, row_estimate: int | None, limit: int
    ) -> Answer | None:
        """None for a table that can't be sorted."""
        answer = None
        for widen in SAMPLE_SIZES:
            query = sample_rows_sql(table, row_estimate, limit, widen)
            try:
                answer = self._read(query, limit)
            except oracledb.DatabaseError:
                return None
            if not is_big_table(row_estimate) or len(answer.taken.rows) >= limit:
                break
        return answer

    def _read(self, query: str, limit: int) -> Answer:
        try:
            return self._reader.read(query, limit=limit)
        except oracledb.NotSupportedError:  # such as a time with a zone's name
            return self._reader.read_cutting_long_values(query, limit)

    def _first_rows(self, table: TableRef, limit: int) -> Answer:
        try:
            return self._read(head_sql(table), limit)
        except ERRORS as e:
            raise QueryExecutionError(
                f"Could not sample {table.qualified_name}: {self._connection.explain(e)}"
            ) from e
