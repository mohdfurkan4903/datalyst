"""Oracle Database 12.1 and later, including Oracle Autonomous Database and
Oracle on Amazon RDS.

Uses python-oracledb in its "thin" mode, which needs no Oracle Client on the
host. Every query runs in a READ ONLY transaction, so the database itself
refuses changes, on top of the query validator and the read-only user an
administrator should give Datalyst.
"""

import re
import time
from collections.abc import Sequence

from datalyst.connectors.connection import ConnectionSettings
from datalyst.connectors.oracle.catalog_sql import MAX_TABLES_PER_QUERY
from datalyst.connectors.oracle.connection import OracleConnection
from datalyst.connectors.oracle.errors import ERRORS
from datalyst.connectors.oracle.introspection import build_fingerprints, build_schema
from datalyst.connectors.oracle.names import schema_name
from datalyst.connectors.oracle.reader import OracleReader
from datalyst.connectors.oracle.samples import OracleSamples
from datalyst.connectors.oracle.validator import OracleQueryValidator
from datalyst.connectors.oracle.versions import product_name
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

_STARTS_A_QUERY = re.compile(
    r"(?:\s|--[^\n]*\n|/\*.*?\*/|\()*(select|with)\b", re.IGNORECASE | re.DOTALL
)


class OracleDataSource(DataSource):
    query_language = "Oracle SQL"
    sql_dialect = "oracle"
    row_limit_syntax = "FETCH FIRST n ROWS ONLY"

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
                "Cloud sign-in is not supported for Oracle: use a user name and "
                "password. (Amazon RDS has no IAM sign-in for Oracle.)"
            )
        schemas = list(include_schemas or [])
        only_schema = schema_name(schemas[0]) if len(schemas) == 1 else None
        self._connection = OracleConnection(
            settings,
            current_schema=only_schema,
            timeout_seconds=timeout_seconds,
            pool_max_size=pool_max_size,
            connect_timeout_seconds=connect_timeout_seconds,
            learn_ssh_host_key=learn_ssh_host_key,
        )
        self._reader = OracleReader(self._connection, schemas)
        self._samples = OracleSamples(self._connection, self._reader)
        self._validator = validator or OracleQueryValidator()
        self._max_rows = max_rows
        # Unqualified names mean the one schema shown, else the user's own.
        self.default_schema = (
            schema_name(self._connection.address.user)
            if only_schema is None
            else only_schema
        )

    @property
    def dialect(self) -> str:
        """What the AI model is told it writes for, version included."""
        if self._connection.version is None:
            try:
                with self._connection.lease():
                    pass  # connecting reads the version
            except ERRORS:
                return "Oracle Database"
        name = product_name(self._connection.version or "")
        return f"Oracle Database {name}".strip()

    @property
    def learned_ssh_host_key(self) -> str | None:
        tunnel = self._connection.tunnel
        return tunnel.learned_host_key if tunnel else None

    def check(self) -> None:
        self._connection.check()

    def close(self) -> None:
        self._connection.close()

    def validate(self, query: str) -> str:
        return self._validator.validate(query)

    def execute(self, query: str) -> QueryResult:
        if not _STARTS_A_QUERY.match(query):
            raise QueryExecutionError("Only SELECT queries can be run.")
        start = time.perf_counter()
        try:
            columns, taken = self._reader.read_cutting_long_values(
                query, self._max_rows
            )
        except ERRORS as e:
            raise query_failed(self._connection.explain(e)) from e
        return taken.result(columns, start)

    def get_schema(self) -> DataSchema:
        return DataSchema(tables=self.describe_tables())

    def fingerprints(self) -> list[TableFingerprint]:
        return build_fingerprints(self._reader.read_catalog())

    def describe_tables(self, tables: Sequence[TableRef] | None = None) -> list[Table]:
        if tables is None:
            return build_schema(self._reader.read_catalog()).tables
        found: list[Table] = []
        for start in range(0, len(tables), MAX_TABLES_PER_QUERY):
            batch = tables[start : start + MAX_TABLES_PER_QUERY]
            found += build_schema(self._reader.read_catalog(batch)).tables
        return found

    def column_stats(self, table: TableRef) -> list[ColumnStats]:
        # Oracle keeps its statistics' values in an internal raw format; the
        # profile is computed from sampled rows instead.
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
