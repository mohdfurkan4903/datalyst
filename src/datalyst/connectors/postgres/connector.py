import time
from collections.abc import Sequence

import psycopg

from datalyst.connectors.postgres.connection import PostgresConnection
from datalyst.connectors.postgres.errors import query_failed
from datalyst.connectors.postgres.introspection import (
    build_column_stats,
    build_fingerprints,
    build_schema,
)
from datalyst.connectors.postgres.reader import PostgresReader
from datalyst.connectors.postgres.samples import PostgresSamples
from datalyst.connectors.postgres.validator import PostgresQueryValidator
from datalyst.core.connection import ConnectionSettings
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


class PostgresDataSource(DataSource):
    dialect = "PostgreSQL"
    query_language = "SQL"
    query_guide = (
        "- Days between two columns or rows: EXTRACT(DAY FROM later - earlier) for full "
        "days, EXTRACT(EPOCH FROM later - earlier) / 86400 with parts of days. Not "
        "later::date - earlier::date: it counts the midnights passed. Only between two "
        "columns of type date is it later - earlier. To filter by age, compare the column "
        "with NOW() - INTERVAL '180 days'."
    )

    def __init__(
        self,
        url: str | ConnectionSettings,
        *,
        timeout_seconds: float = 30,
        max_rows: int = 1000,
        include_schemas: list[str] | None = None,
        sample_values: bool = True,
        validator: QueryValidator | None = None,
        pool_min_size: int = 1,
        pool_max_size: int = 5,
        connect_timeout_seconds: float = 10,
        learn_ssh_host_key: bool = False,
    ) -> None:
        settings = (
            url if isinstance(url, ConnectionSettings) else ConnectionSettings(url=url)
        )
        self._connection = PostgresConnection(
            settings,
            timeout_seconds=timeout_seconds,
            pool_min_size=pool_min_size,
            pool_max_size=pool_max_size,
            connect_timeout_seconds=connect_timeout_seconds,
            learn_ssh_host_key=learn_ssh_host_key,
        )
        self._reader = PostgresReader(
            self._connection, include_schemas or [], with_sample_values=sample_values
        )
        self._samples = PostgresSamples(self._connection, self._reader)
        self._validator = validator or PostgresQueryValidator()
        self._max_rows = max_rows

    @property
    def learned_ssh_host_key(self) -> str | None:
        """The SSH server's key, when this connection learned it (first test)."""
        tunnel = self._connection.tunnel
        return tunnel.learned_host_key if tunnel else None

    def check(self) -> None:
        self._connection.check()

    def close(self) -> None:
        self._connection.close()

    def validate(self, query: str) -> str:
        return self._validator.validate(query)

    def execute(self, query: str) -> QueryResult:
        start = time.perf_counter()
        try:
            answer = self._reader.read_cutting_long_values(query, self._max_rows)
        except psycopg.Error as e:
            raise query_failed(e) from e
        return answer.taken.result(answer.columns, start)

    def get_schema(self) -> DataSchema:
        return DataSchema(tables=self.describe_tables())

    def fingerprints(self) -> list[TableFingerprint]:
        return build_fingerprints(self._reader.read_fingerprints())

    def describe_tables(self, tables: Sequence[TableRef] | None = None) -> list[Table]:
        if tables is not None and not tables:
            return []
        return build_schema(self._reader.read_catalog(tables)).tables

    def column_stats(self, table: TableRef) -> list[ColumnStats]:
        relation = self._reader.find_relation(table)
        rows = self._reader.read_column_stats(table)
        return build_column_stats(rows, relation.row_estimate)

    def sample_rows(self, table: TableRef, limit: int = 100) -> QueryResult:
        return self._samples.sample_rows(table, limit)

    def top_values(
        self, column: ColumnRef, limit: int = 50, scan_rows: int = 10_000
    ) -> list[ValueCount]:
        return self._samples.top_values(column, limit, scan_rows)

    def containment(
        self, child: ColumnRef, parent: ColumnRef, sample_size: int = 1000
    ) -> Containment:
        return self._samples.containment(child, parent, sample_size)
