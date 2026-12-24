import time

from datalyst.connectors.mysql.profiling import (
    containment_sql,
    sample_rows_sql,
    top_values_sql,
)
from datalyst.connectors.mysql.reader import MySQLReader
from datalyst.core.models import (
    ColumnRef,
    Containment,
    QueryResult,
    TableRef,
    ValueCount,
)

# Rows read for each different value that containment compares.
ROWS_PER_COMPARED_VALUE = 20


class MySQLSamples:
    """Looks at some of a table's data, never all of a big one."""

    def __init__(self, reader: MySQLReader) -> None:
        self._reader = reader

    def sample_rows(self, table: TableRef, limit: int) -> QueryResult:
        relation = self._reader.find_relation(table)
        query, parameters = sample_rows_sql(table, relation, limit)
        start = time.perf_counter()
        answer = self._reader.read_all(
            query, parameters, f"sample {table.qualified_name}"
        )
        return answer.taken.result(answer.columns, start)

    def top_values(
        self, column: ColumnRef, limit: int, scan_rows: int
    ) -> list[ValueCount]:
        query, parameters = top_values_sql(column, scan_rows, limit)
        rows = self._reader.fetch(
            query, parameters, f"read values of {column.qualified_name}"
        )
        return [ValueCount(value=row["value"], count=int(row["count"])) for row in rows]

    def containment(
        self, child: ColumnRef, parent: ColumnRef, sample_size: int
    ) -> Containment:
        scan_rows = sample_size * ROWS_PER_COMPARED_VALUE
        query, parameters = containment_sql(child, parent, scan_rows, sample_size)
        [row] = self._reader.fetch(
            query,
            parameters,
            f"compare {child.qualified_name} with {parent.qualified_name}",
        )
        return Containment(sampled=int(row["sampled"]), matched=int(row["matched"]))
