import time
from collections.abc import Sequence

import pymysql

from datalyst.connectors.mysql.connection import MySQLConnection
from datalyst.connectors.mysql.errors import explain_error
from datalyst.connectors.mysql.introspection import build_fingerprints, build_schema
from datalyst.connectors.mysql.reader import MySQLReader
from datalyst.connectors.mysql.samples import MySQLSamples
from datalyst.connectors.mysql.validator import MySQLQueryValidator
from datalyst.connectors.mysql.versions import product_name
from datalyst.core.connection import ConnectionSettings
from datalyst.core.exceptions import query_failed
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


class MySQLDataSource(DataSource):
    """MySQL 8.0+ and MariaDB 10.11+ (MariaDB speaks the same protocol)."""

    query_language = "SQL"
    sql_dialect = "mysql"
    text_date_function = "STR_TO_DATE(column, '<format such as %d/%m/%Y>')"
    query_guide = (
        "- How long something took, such as from order to delivery: "
        "TIMESTAMPDIFF(DAY, start, end) for full days, or "
        "TIMESTAMPDIFF(SECOND, start, end) / 86400 with parts of days. DATEDIFF counts "
        "the midnights passed. To filter by age, compare the column with "
        "NOW() - INTERVAL 180 DAY instead."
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
        self._connection = MySQLConnection(
            settings,
            timeout_seconds=timeout_seconds,
            pool_max_size=pool_max_size,
            connect_timeout_seconds=connect_timeout_seconds,
            learn_ssh_host_key=learn_ssh_host_key,
        )
        database = self._connection.address.database
        schemas = list(include_schemas or [])
        if not schemas and database:
            schemas = [database]
        self.default_schema = database or (schemas[0] if schemas else "")
        self._reader = MySQLReader(self._connection, schemas)
        self._samples = MySQLSamples(self._reader)
        self._validator = validator or MySQLQueryValidator()
        self._max_rows = max_rows

    @property
    def dialect(self) -> str:
        """What the AI model is told it writes for: MariaDB differs from MySQL
        in places (JSON functions, for one), so say which it is."""
        if self._connection.server_version is None:
            try:
                with self._connection.lease():
                    pass  # connecting reads the server version
            except (pymysql.MySQLError, OSError):
                return "MySQL"  # unreachable now; asking will report why
        return product_name(self._connection.server_version or "")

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
            answer = self._reader.read_first_rows(query, self._max_rows)
        except pymysql.MySQLError as e:
            raise query_failed(explain_error(e)) from e
        return answer.taken.result(answer.columns, start)

    def get_schema(self) -> DataSchema:
        return DataSchema(tables=self.describe_tables())

    def fingerprints(self) -> list[TableFingerprint]:
        return build_fingerprints(self._reader.read_catalog())

    def describe_tables(self, tables: Sequence[TableRef] | None = None) -> list[Table]:
        if tables is not None and not tables:
            return []
        return build_schema(self._reader.read_catalog(tables)).tables

    def column_stats(self, table: TableRef) -> list[ColumnStats]:
        # MySQL keeps no per-column statistics the way PostgreSQL does, so the
        # profile is computed from the sampled rows alone.
        return []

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
