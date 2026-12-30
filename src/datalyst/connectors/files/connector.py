import time
from collections.abc import Sequence
from pathlib import Path

import duckdb

from datalyst.connectors.files.folders import folder_of
from datalyst.connectors.files.introspection import (
    SCHEMA,
    read_fingerprints,
    read_tables,
)
from datalyst.connectors.files.long_values import cut_sql, long_positions
from datalyst.connectors.files.profiling import (
    containment_sql,
    sample_rows_sql,
    top_values_sql,
)
from datalyst.connectors.files.tables_database import TablesDatabase, error_text
from datalyst.connectors.files.validator import FilesQueryValidator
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
from datalyst.core.rows import Taken, put_back, take_rows


class FilesDataSource(DataSource):
    """Uploaded files, kept as one Parquet file per table in a folder and queried
    with DuckDB. The URL is ``files://<folder name>``."""

    dialect = "DuckDB"
    query_language = "SQL"
    sql_dialect = "duckdb"
    default_schema = SCHEMA
    text_date_function = "strptime(column, '<format such as %d/%m/%Y>')"
    query_guide = (
        "- How long something took, such as from order to delivery: "
        "date_sub('day', start, end) for full days, or "
        "date_sub('second', start, end) / 86400 with parts of days. "
        "date_diff('day', start, end) counts the midnights passed. To filter by age, "
        "compare the column with current_timestamp - INTERVAL 180 DAY instead."
    )

    def __init__(
        self,
        url: str,
        files_dir: Path,
        *,
        timeout_seconds: float = 30,
        max_rows: int = 1000,
        validator: QueryValidator | None = None,
    ) -> None:
        self.directory = folder_of(url, files_dir)
        self._timeout_seconds = timeout_seconds
        self._max_rows = max_rows
        self._validator = validator or FilesQueryValidator()
        self._database = TablesDatabase(self.directory, timeout_seconds)

    def validate(self, query: str) -> str:
        return self._validator.validate(query)

    def check(self) -> None:
        if not self.directory.is_dir():
            raise QueryExecutionError("The uploaded files are missing on this server.")
        self._database.refresh()

    def close(self) -> None:
        self._database.close()

    def execute(self, query: str) -> QueryResult:
        start = time.perf_counter()
        with self._database.cursor() as cursor:
            try:
                columns, taken = _read_answer(cursor, query, self._max_rows)
            except duckdb.InterruptException as e:
                raise QueryExecutionError(
                    f"The query ran longer than {self._timeout_seconds:g} seconds and "
                    "was stopped."
                ) from e
            except duckdb.Error as e:
                raise QueryExecutionError(error_text(e)) from e
        return taken.result(columns, start)

    def get_schema(self) -> DataSchema:
        return DataSchema(tables=self.describe_tables())

    def fingerprints(self) -> list[TableFingerprint]:
        return read_fingerprints(self._database)

    def describe_tables(self, tables: Sequence[TableRef] | None = None) -> list[Table]:
        return read_tables(self._database, tables)

    def column_stats(self, table: TableRef) -> list[ColumnStats]:
        return []

    def sample_rows(self, table: TableRef, limit: int = 100) -> QueryResult:
        start = time.perf_counter()
        columns, rows = self._database.read_with_names(
            sample_rows_sql(table, limit), f"sample {table.name}"
        )
        return QueryResult(
            columns=columns,
            rows=[list(row) for row in rows],
            row_count=len(rows),
            elapsed_ms=round((time.perf_counter() - start) * 1000, 2),
        )

    def top_values(
        self, column: ColumnRef, limit: int = 50, scan_rows: int = 10_000
    ) -> list[ValueCount]:
        rows = self._database.read(
            top_values_sql(column, scan_rows, limit),
            f"read values of {column.qualified_name}",
        )
        return [ValueCount(value=value, count=count) for value, count in rows]

    def containment(
        self, child: ColumnRef, parent: ColumnRef, sample_size: int = 1000
    ) -> Containment:
        rows = self._database.read(
            containment_sql(child, parent, sample_size * 20, sample_size),
            f"compare {child.qualified_name} with {parent.qualified_name}",
        )
        return Containment(sampled=rows[0][0], matched=rows[0][1])


def _read_answer(
    cursor: duckdb.DuckDBPyConnection, query: str, max_rows: int
) -> tuple[list[str], Taken]:
    """The names of the columns, and the rows."""
    described = cursor.execute(f"DESCRIBE {query}").fetchall()
    columns = [name for name, *_ in described]
    types = [data_type for _, data_type, *_ in described]
    cut_positions = long_positions(types)
    # One row more, to know whether there are more.
    cursor.execute(cut_sql(query, types, cut_positions, max_rows + 1))
    rows = put_back(iter(cursor.fetchone, None), cut_positions, len(columns))
    return columns, take_rows(rows, max_rows)
