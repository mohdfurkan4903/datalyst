import time

import psycopg

from datalyst.connectors.postgres.connection import PostgresConnection
from datalyst.connectors.postgres.profiling import (
    containment_sql,
    first_rows_sql,
    is_big_table,
    sample_rows_sql,
    top_values_sql,
)
from datalyst.connectors.postgres.reader import PostgresReader
from datalyst.core.exceptions import QueryExecutionError
from datalyst.core.models import (
    ColumnRef,
    Containment,
    QueryResult,
    TableRef,
    ValueCount,
)
from datalyst.core.rows import Taken

# Rows read for each different value that containment compares.
ROWS_PER_COMPARED_VALUE = 20


class PostgresSamples:
    """Looks at some of a table's data, never all of a big one."""

    def __init__(self, connection: PostgresConnection, reader: PostgresReader) -> None:
        self._connection = connection
        self._reader = reader

    def sample_rows(self, table: TableRef, limit: int) -> QueryResult:
        relation = self._reader.find_relation(table)
        query = sample_rows_sql(table, relation, limit)
        parameters = {"limit": limit}
        start = time.perf_counter()
        try:
            with self._connection.read_only_cursor() as cursor:
                rows = cursor.execute(query, parameters).fetchall()
                columns = [column.name for column in cursor.description or []]
                if is_big_table(relation) and len(rows) < limit:
                    # The random blocks held too few rows.
                    cursor.execute(first_rows_sql(table), parameters)
                    rows = cursor.fetchall()
        except psycopg.Error as e:
            raise QueryExecutionError(
                f"Could not sample {table.qualified_name}: {e}"
            ) from e
        return Taken([list(row) for row in rows]).result(columns, start)

    def top_values(
        self, column: ColumnRef, limit: int, scan_rows: int
    ) -> list[ValueCount]:
        relation = self._reader.find_relation(column.table)
        rows = self._reader.fetch(
            top_values_sql(column, relation, scan_rows),
            {"limit": limit, "scan_rows": scan_rows},
            f"read values of {column.qualified_name}",
        )
        return [ValueCount(value=row["value"], count=row["count"]) for row in rows]

    def containment(
        self, child: ColumnRef, parent: ColumnRef, sample_size: int
    ) -> Containment:
        child_relation = self._reader.find_relation(child.table)
        scan_rows = sample_size * ROWS_PER_COMPARED_VALUE
        [row] = self._reader.fetch(
            containment_sql(child, child_relation, parent, scan_rows),
            {"scan_rows": scan_rows, "sample_size": sample_size},
            f"compare {child.qualified_name} with {parent.qualified_name}",
        )
        return Containment(sampled=row["sampled"], matched=row["matched"])
