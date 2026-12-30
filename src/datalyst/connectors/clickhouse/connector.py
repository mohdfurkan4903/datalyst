"""ClickHouse 24.3 and later, including ClickHouse Cloud, over its HTTP
interface (port 8123, or 8443 with TLS).

Every query is sent with the ``readonly`` setting, so the server itself refuses
changes as well as reading files, web addresses and other servers, on top of
the query validator and the read-only user an administrator should give
Datalyst.
"""

import time
from collections.abc import Sequence

from datalyst.connectors.answering import no_answer
from datalyst.connectors.clickhouse.address import Address
from datalyst.connectors.clickhouse.connection import ClickHouseConnection
from datalyst.connectors.clickhouse.errors import ERRORS, TIMEOUT_MESSAGE
from datalyst.connectors.clickhouse.introspection import (
    MAX_TABLES_PER_QUERY,
    build_fingerprints,
    build_schema,
)
from datalyst.connectors.clickhouse.profiling import sample_rows_sql
from datalyst.connectors.clickhouse.reader import ClickHouseReader
from datalyst.connectors.clickhouse.statistics import ClickHouseStatistics
from datalyst.connectors.clickhouse.validator import ClickHouseQueryValidator
from datalyst.core.connection import ConnectionSettings
from datalyst.core.exceptions import (
    ConfigurationError,
    QueryExecutionError,
    query_failed,
)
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
from datalyst.core.rows import MAX_READ_BYTES


class ClickHouseDataSource(DataSource):
    query_language = "ClickHouse SQL"
    sql_dialect = "clickhouse"
    text_date_function = "parseDateTimeBestEffortOrNull(column)"
    query_guide = (
        "- Decimal columns cut the result of a division to their own decimals. For "
        "shares, averages per something and percentages, divide "
        "toFloat64(total) by toFloat64(count).\n"
        "- dateDiff('day', a, b) counts the midnights passed, not the time between. For "
        "full days use age('day', a, b), and for parts of days "
        "dateDiff('second', a, b) / 86400.\n"
        "- lagInFrame gives 0 or the year 1970 where there is no earlier row. Write "
        "lagInFrame(toNullable(column)), which gives NULL there."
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
        if settings.cloud_auth:
            raise ConfigurationError(
                "Cloud sign-in is not supported for ClickHouse: use a user name and "
                "password, or a client certificate."
            )
        self._address = Address.parse(settings.url, settings.tls)
        # The database in the address is the one shown, unless others are named.
        self._databases = list(include_schemas or [])
        if not self._databases and self._address.database:
            self._databases = [self._address.database]
        self.default_schema = _default_database(self._address, self._databases)
        self._connection = ClickHouseConnection(
            settings,
            self._address,
            self.default_schema,
            timeout_seconds=timeout_seconds,
            pool_max_size=pool_max_size,
            connect_timeout_seconds=connect_timeout_seconds,
            learn_ssh_host_key=learn_ssh_host_key,
        )
        self._reader = ClickHouseReader(self._connection)
        self._statistics = ClickHouseStatistics(self._connection, self._reader)
        self._validator = validator or ClickHouseQueryValidator()
        self._max_rows = max_rows

    @property
    def dialect(self) -> str:
        """What the AI model is told it writes for, version included."""
        try:
            version = self._connection.client().server_version
        except (*ERRORS, QueryExecutionError):
            return "ClickHouse"
        return f"ClickHouse {'.'.join(version.split('.')[:2])}"

    @property
    def learned_ssh_host_key(self) -> str | None:
        tunnel = self._connection.tunnel
        return tunnel.learned_host_key if tunnel else None

    def check(self) -> None:
        if self._connection.tunnel is not None:
            self._connection.tunnel.check_remote()
        try:
            self._reader.read("SELECT 1")
        except ERRORS as e:
            message = self._connection.explain(e)
            if message == TIMEOUT_MESSAGE:
                message = no_answer(
                    "ClickHouse", self._address.host, self._address.port
                )
            raise QueryExecutionError(message) from e

    def close(self) -> None:
        self._connection.close()

    def validate(self, query: str) -> str:
        return self._validator.validate(query)

    def execute(self, query: str) -> QueryResult:
        start = time.perf_counter()
        try:
            columns, taken = self._reader.read(
                query,
                max_rows=self._max_rows,
                max_bytes=MAX_READ_BYTES,
                # Otherwise a sorted answer comes in blocks of 65,000 rows.
                settings={"limit": self._max_rows + 1},
            )
        except ERRORS as e:
            raise query_failed(self._connection.explain(e)) from e
        return taken.result(columns, start)

    def get_schema(self) -> DataSchema:
        return DataSchema(tables=self.describe_tables())

    def fingerprints(self) -> list[TableFingerprint]:
        return build_fingerprints(*self._reader.read_catalog(self._databases))

    def describe_tables(self, tables: Sequence[TableRef] | None = None) -> list[Table]:
        if tables is None:
            return build_schema(*self._reader.read_catalog(self._databases)).tables
        described: list[Table] = []
        for start in range(0, len(tables), MAX_TABLES_PER_QUERY):
            batch = tables[start : start + MAX_TABLES_PER_QUERY]
            catalog = self._reader.read_catalog(self._databases, batch)
            described += build_schema(*catalog).tables
        return described

    def sample_rows(self, table: TableRef, limit: int = 100) -> QueryResult:
        stored = self._reader.find_table(table)
        if stored is None:
            raise QueryExecutionError(f"Table {table.qualified_name} does not exist.")
        # Half-finished aggregates are binary data, not values.
        readable = [
            column["name"]
            for column in stored.columns
            if not column["type"].startswith("AggregateFunction")
        ]
        if not readable:
            return QueryResult(columns=[], rows=[], row_count=0, elapsed_ms=0)
        start = time.perf_counter()
        columns, taken = self._reader.read_or_explain(
            sample_rows_sql(table, readable, stored.row_count, limit, stored.in_parts),
            f"sample {table.qualified_name}",
            max_rows=limit,
            settings={"final": 0},
        )
        return taken.result(columns, start)

    def column_stats(self, table: TableRef) -> list[ColumnStats]:
        return self._statistics.column_stats(table)

    def top_values(
        self, column: ColumnRef, limit: int = 50, scan_rows: int = 10_000
    ) -> list[ValueCount]:
        return self._statistics.top_values(column, limit, scan_rows)

    def containment(
        self, child: ColumnRef, parent: ColumnRef, sample_size: int = 1000
    ) -> Containment:
        return self._statistics.containment(child, parent, sample_size)


def _default_database(address: Address, databases: list[str]) -> str:
    """Where a table is looked for when a query doesn't name its database."""
    if address.database:
        return address.database
    return databases[0] if len(databases) == 1 else "default"
