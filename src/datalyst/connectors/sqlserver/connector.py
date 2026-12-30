"""SQL Server 2017 and later, Azure SQL Database and Azure SQL Managed Instance.

Uses python-tds, a pure-Python driver: nothing to install on the host (no
ODBC driver). TLS is set up by ``tls.py``.

SQL Server has no read-only session setting, so every query runs inside a
transaction that is rolled back afterwards: whatever a query might change is
undone, on top of the query validator and the read-only login an
administrator should give Datalyst.
"""

import time
from collections.abc import Sequence

from datalyst.connectors.sqlserver.catalog_queries import MAX_TABLES_PER_QUERY
from datalyst.connectors.sqlserver.connection import ConnectionOpener
from datalyst.connectors.sqlserver.errors import ERRORS
from datalyst.connectors.sqlserver.introspection import build_fingerprints, build_tables
from datalyst.connectors.sqlserver.pool import ConnectionPool
from datalyst.connectors.sqlserver.profiling import (
    containment_sql,
    sample_rows_sql,
    top_values_sql,
)
from datalyst.connectors.sqlserver.reader import SqlServerReader
from datalyst.connectors.sqlserver.validator import SqlServerQueryValidator
from datalyst.core.connection import ConnectionSettings
from datalyst.core.exceptions import QueryExecutionError, query_failed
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

DEFAULT_SCHEMA = "dbo"
# Rows read to find one value to compare: many rows can hold the same one.
SCANNED_ROWS_PER_VALUE = 20


class SqlServerDataSource(DataSource):
    query_language = "T-SQL"
    sql_dialect = "tsql"
    default_schema = DEFAULT_SCHEMA
    text_date_function = (
        "TRY_CONVERT(date, column, <style such as 103 for dd/mm/yyyy, "
        "101 for mm/dd/yyyy, 23 for yyyy-mm-dd>)"
    )
    row_limit_syntax = "TOP (n)"
    query_guide = (
        "- Whole numbers lose their decimals: 1 / 3 is 0 and the AVG of 1 and 2 is 1. "
        "Multiply by 1.0 first: AVG(1.0 * column), 1.0 * a / b.\n"
        "- DATEDIFF counts the midnights or full hours passed, not the time between. "
        "For the time between two moments, divide seconds: "
        "DATEDIFF_BIG(second, a, b) / 86400.0 days. For full days, use FLOOR on it.\n"
        "- A median is SELECT DISTINCT PERCENTILE_CONT(0.5) WITHIN GROUP "
        "(ORDER BY value) OVER () from a subquery with one row for each value, without "
        "GROUP BY. For one median per group, use OVER (PARTITION BY group)."
    )

    def __init__(
        self,
        url: str | ConnectionSettings,
        *,
        timeout_seconds: float = 30,
        max_rows: int = 1000,
        include_schemas: list[str] | None = None,
        validator: QueryValidator | None = None,
        pool_max_size: int = 5,
        connect_timeout_seconds: float = 10,
        learn_ssh_host_key: bool = False,
    ) -> None:
        settings = (
            url if isinstance(url, ConnectionSettings) else ConnectionSettings(url=url)
        )
        self._opener = ConnectionOpener(
            settings,
            query_timeout_seconds=timeout_seconds,
            connect_timeout_seconds=connect_timeout_seconds,
            learn_ssh_host_key=learn_ssh_host_key,
        )
        self._validator = validator or SqlServerQueryValidator(
            self._opener.address.database
        )
        self._pool = ConnectionPool(
            self._opener.open, pool_max_size, connect_timeout_seconds
        )
        self._reader = SqlServerReader(
            self._pool, self._opener.explain, list(include_schemas or [])
        )
        self._max_rows = max_rows

    @property
    def dialect(self) -> str:
        """What the AI model is told it writes for: the product and version
        decide which functions exist (GREATEST, STRING_AGG, DATETRUNC...)."""
        if self._opener.server_version is None:
            try:
                with self._pool.lease():
                    pass  # connecting reads the version
            except (*ERRORS, QueryExecutionError):
                return "SQL Server"  # unreachable now; asking will report why
        version = self._opener.server_version
        return version.product_name if version else "SQL Server"

    @property
    def learned_ssh_host_key(self) -> str | None:
        tunnel = self._opener.tunnel
        return tunnel.learned_host_key if tunnel else None

    def check(self) -> None:
        self._opener.check()

    def close(self) -> None:
        self._pool.close()
        self._opener.close()

    def validate(self, query: str) -> str:
        return self._validator.validate(query)

    def execute(self, query: str) -> QueryResult:
        start = time.perf_counter()
        try:
            with self._pool.lease() as lease, lease.cursor() as cursor:
                cursor.execute(query)
                columns = [column[0] for column in cursor.description or []]
                found = iter(cursor.fetchone, None) if cursor.description else []
                taken = take_rows(found, self._max_rows)
                if taken.more:
                    # The rest of the result is still on the wire: drop the
                    # connection rather than read it all.
                    lease.discard()
        except ERRORS as e:
            raise query_failed(self._opener.explain(e)) from e
        return taken.result(columns, start)

    def get_schema(self) -> DataSchema:
        return DataSchema(tables=self.describe_tables())

    def fingerprints(self) -> list[TableFingerprint]:
        return build_fingerprints(self._reader.read_catalog())

    def describe_tables(self, tables: Sequence[TableRef] | None = None) -> list[Table]:
        if tables is None:
            return build_tables(self._reader.read_catalog())
        found: list[Table] = []
        for start in range(0, len(tables), MAX_TABLES_PER_QUERY):
            batch = tables[start : start + MAX_TABLES_PER_QUERY]
            found += build_tables(self._reader.read_catalog(batch))
        return found

    def column_stats(self, table: TableRef) -> list[ColumnStats]:
        # SQL Server's statistics are histograms per index or statistics
        # object, read with DBCC; the profile is computed from sampled rows.
        return []

    def sample_rows(self, table: TableRef, limit: int = 100) -> QueryResult:
        kind, row_estimate = self._reader.find_relation(table)
        query, params = sample_rows_sql(table, kind, row_estimate, limit)
        start = time.perf_counter()
        columns, rows = self._reader.read_rows(
            query, params, f"sample {table.qualified_name}"
        )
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
        rows = self._reader.read_dicts(
            query, params, f"read values of {column.qualified_name}"
        )
        return [ValueCount(value=row["value"], count=int(row["count"])) for row in rows]

    def containment(
        self, child: ColumnRef, parent: ColumnRef, sample_size: int = 1000
    ) -> Containment:
        scan_rows = sample_size * SCANNED_ROWS_PER_VALUE
        query, params = containment_sql(child, parent, scan_rows, sample_size)
        rows = self._reader.read_dicts(
            query,
            params,
            f"compare {child.qualified_name} with {parent.qualified_name}",
        )
        return Containment(
            sampled=int(rows[0]["sampled"]), matched=int(rows[0]["matched"])
        )
