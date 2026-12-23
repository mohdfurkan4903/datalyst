import logging
import time
from collections.abc import Iterator, Sequence
from contextlib import closing, contextmanager
from typing import Any

import psycopg
from psycopg import generators, sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo
from psycopg.pq import ExecStatus
from psycopg.pq.abc import PGresult
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool, PoolTimeout

from datalyst.connectors.cloud_auth import TokenSource, token_source
from datalyst.connectors.connection import (
    VERIFYING,
    ConnectionSettings,
    TlsMode,
    explain_tls_problem,
)
from datalyst.connectors.pem_files import PemFiles
from datalyst.connectors.postgres.dates import keep_odd_dates
from datalyst.connectors.postgres.introspection import (
    COLUMNS_SQL,
    CONSTRAINTS_SQL,
    FINGERPRINTS_SQL,
    RELATION_KINDS,
    SAMPLE_MAX_DISTINCT,
    SAMPLE_VALUES_SQL,
    build_fingerprints,
    build_schema,
    relation_filter,
)
from datalyst.connectors.postgres.profiling import (
    COLUMN_STATS_SQL,
    FULL_SCAN_MAX_ROWS,
    RELATION_INFO_SQL,
    build_column_stats,
    containment_sql,
    identifier,
    sample_rows_sql,
    sampled_source,
    top_values_sql,
)
from datalyst.connectors.postgres.validator import PostgresQueryValidator
from datalyst.connectors.tunnel import Tunnel
from datalyst.core.exceptions import (
    ConfigurationError,
    DatabaseUnreachableError,
    QueryExecutionError,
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
    TableKind,
    TableRef,
    ValueCount,
)
from datalyst.core.rows import MAX_CELL_BYTES, MAX_CELL_CHARS, put_back, take_rows

logger = logging.getLogger(__name__)

Query = str | sql.Composable
DEFAULT_PORT = 5432

TIMEOUT_MESSAGE = (
    "Query execution was interrupted: it ran longer than the maximum execution time."
)


TEXT_TYPES = frozenset({25, 1042, 1043})  # text, char, varchar
BYTEA = 17
# Types whose values are never long, by their fixed numbers in pg_type: boolean,
# "char", name, the integers, oid, the floats, money, macaddr, inet, cidr, the dates
# and times, numeric and uuid.
SHORT_TYPES = frozenset(
    {16, 18, 19, 20, 21, 23, 26, 700, 701, 790, 829, 869, 650}
    | {1082, 1083, 1114, 1184, 1186, 1266, 1700, 2950}
)


class PostgresDataSource(DataSource):
    dialect = "PostgreSQL"
    query_language = "SQL"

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
        connection = (
            url if isinstance(url, ConnectionSettings) else ConnectionSettings(url=url)
        )
        self._files = PemFiles()
        self._tunnel: Tunnel | None = None
        self._token: TokenSource | None = None
        self._base = self._prepare(
            connection, connect_timeout_seconds, learn_ssh_host_key
        )
        self._connect_timeout = connect_timeout_seconds
        self._timeout_ms = int(timeout_seconds * 1000)
        self._max_rows = max_rows
        self._include_schemas = set(include_schemas or [])
        self._sample_values = sample_values
        self._validator = validator or PostgresQueryValidator()
        self._pool = ConnectionPool(
            self._conninfo,
            min_size=pool_min_size,
            max_size=pool_max_size,
            timeout=connect_timeout_seconds,
            configure=_make_read_only,
            # Connections die when the server restarts, and with the SSH session of
            # a tunnel: check each one before use, so that costs no failed query.
            check=ConnectionPool.check_connection,
            open=True,
        )

    def validate(self, query: str) -> str:
        return self._validator.validate(query)

    def check(self) -> None:
        # A direct connection reports why it failed (wrong password, unknown
        # database); the pool only reports that it timed out.
        try:
            if self._tunnel is not None:
                self._tunnel.check_remote()
            with psycopg.connect(
                self._conninfo(), connect_timeout=max(1, int(self._connect_timeout))
            ) as conn:
                conn.read_only = True
                conn.execute("SELECT 1")
        except psycopg.Error as e:
            raise QueryExecutionError(_connection_problem(e)) from e

    @property
    def learned_ssh_host_key(self) -> str | None:
        """The SSH server's key, when this connection learned it (first test)."""
        return self._tunnel.learned_host_key if self._tunnel else None

    def execute(self, query: str) -> QueryResult:
        start = time.perf_counter()
        try:
            # Streamed: a plain execute would first hold every row in memory.
            with self._read_only() as cur:
                columns, types = _columns(cur.connection, query)
                long = [i for i, oid in enumerate(types) if oid not in SHORT_TYPES]
                if long:
                    query = _cut_sql(query, types, long)
                with closing(cur.stream(query)) as found:
                    rows = put_back(found, long, len(columns))
                    taken = take_rows(rows, self._max_rows)
        except psycopg.errors.QueryCanceled as e:
            raise QueryExecutionError(
                TIMEOUT_MESSAGE if "timeout" in str(e) else str(e).strip()
            ) from e
        except PoolTimeout as e:
            raise DatabaseUnreachableError(str(e)) from e
        except psycopg.Error as e:
            raise QueryExecutionError(str(e).strip()) from e

        return taken.result(columns, start)

    def get_schema(self) -> DataSchema:
        return DataSchema(tables=self.describe_tables())

    def fingerprints(self) -> list[TableFingerprint]:
        rows = self._fetch(FINGERPRINTS_SQL, self._filter(None), "read the tables")
        return build_fingerprints(rows)

    def describe_tables(self, tables: Sequence[TableRef] | None = None) -> list[Table]:
        if tables is not None and not tables:
            return []
        params = self._filter(tables)
        try:
            with self._read_only(dict_row) as cur:
                column_rows = cur.execute(COLUMNS_SQL, params).fetchall()
                constraint_rows = cur.execute(CONSTRAINTS_SQL, params).fetchall()
                sample_rows = (
                    self._sample_rows(cur, params) if self._sample_values else []
                )
        except (psycopg.Error, PoolTimeout) as e:
            raise QueryExecutionError(f"Could not read the tables: {e}") from e
        return build_schema(column_rows, constraint_rows, sample_rows).tables

    def column_stats(self, table: TableRef) -> list[ColumnStats]:
        _, row_estimate = self._relation_info(table)
        rows = self._fetch(
            COLUMN_STATS_SQL,
            {"schema": table.schema_name, "table": table.name},
            f"read statistics for {table.qualified_name}",
        )
        return build_column_stats(rows, row_estimate)

    def sample_rows(self, table: TableRef, limit: int = 100) -> QueryResult:
        kind, row_estimate = self._relation_info(table)
        is_table = kind == TableKind.TABLE
        tablesampled = is_table and (row_estimate or 0) > FULL_SCAN_MAX_ROWS
        source = sampled_source(table, kind, row_estimate, limit)
        start = time.perf_counter()
        try:
            with self._read_only() as cur:
                query = sample_rows_sql(source, randomize=is_table and not tablesampled)
                cur.execute(query, {"limit": limit})
                columns = [d.name for d in cur.description or []]
                rows = cur.fetchall()
                if tablesampled and len(rows) < limit:
                    plain = sample_rows_sql(identifier(table), randomize=False)
                    cur.execute(plain, {"limit": limit})
                    rows = cur.fetchall()
        except (psycopg.Error, PoolTimeout) as e:
            raise QueryExecutionError(
                f"Could not sample {table.qualified_name}: {e}"
            ) from e
        return QueryResult(
            columns=columns,
            rows=[list(row) for row in rows],
            row_count=len(rows),
            elapsed_ms=round((time.perf_counter() - start) * 1000, 2),
        )

    def top_values(
        self, column: ColumnRef, limit: int = 50, scan_rows: int = 10_000
    ) -> list[ValueCount]:
        kind, row_estimate = self._relation_info(column.table)
        source = sampled_source(column.table, kind, row_estimate, scan_rows)
        rows = self._fetch(
            top_values_sql(source, column),
            {"limit": limit, "scan_rows": scan_rows},
            f"read values of {column.qualified_name}",
        )
        return [ValueCount(value=row["value"], count=row["count"]) for row in rows]

    def containment(
        self, child: ColumnRef, parent: ColumnRef, sample_size: int = 1000
    ) -> Containment:
        kind, row_estimate = self._relation_info(child.table)
        scan_rows = sample_size * 20
        source = sampled_source(child.table, kind, row_estimate, scan_rows)
        rows = self._fetch(
            containment_sql(source, child, parent),
            {"scan_rows": scan_rows, "sample_size": sample_size},
            f"compare {child.qualified_name} with {parent.qualified_name}",
        )
        return Containment(sampled=rows[0]["sampled"], matched=rows[0]["matched"])

    def close(self) -> None:
        self._pool.close()
        if self._tunnel is not None:
            self._tunnel.close()
        self._files.close()

    def _prepare(
        self, connection: ConnectionSettings, timeout: float, learn: bool
    ) -> dict[str, Any]:
        """The fixed connection parameters; ``_conninfo`` adds what changes
        (the tunnel's port, a fresh token) for each new connection."""
        try:
            params = conninfo_to_dict(connection.url)
        except psycopg.ProgrammingError as e:
            raise ConfigurationError(f"Invalid PostgreSQL address: {e}") from e
        host = str(params.get("host") or "")
        port = int(params.get("port") or DEFAULT_PORT)
        tls = connection.tls
        mode = tls.mode if tls else None
        if connection.cloud_auth and mode in (None, TlsMode.PREFER):
            mode = TlsMode.REQUIRE  # cloud sign-in only works encrypted
        if mode is not None:
            params["sslmode"] = mode.value
        if tls and tls.ca_cert:
            params["sslrootcert"] = self._files.write("ca.pem", tls.ca_cert)
        elif mode in VERIFYING and "sslrootcert" not in params:
            # The operating system's trusted CAs, as for public cloud servers.
            params["sslrootcert"] = "system"
        if tls and tls.client_cert and tls.client_key:
            params["sslcert"] = self._files.write("client.pem", tls.client_cert)
            params["sslkey"] = self._files.write("client.key", tls.client_key)
        if connection.ssh:
            if not host or "," in host or host.startswith("/"):
                raise ConfigurationError(
                    "An SSH tunnel needs one database host name in the address."
                )
            self._tunnel = Tunnel(
                connection.ssh,
                host,
                port,
                timeout_seconds=timeout,
                learn_host_key=learn,
            )
        if connection.cloud_auth:
            self._token = token_source(
                connection.cloud_auth, host, port, str(params.get("user") or "")
            )
        return params

    def _conninfo(self) -> str:
        params = dict(self._base)
        if self._tunnel is not None:
            # Connect to the tunnel; TLS still checks the real host name.
            params["hostaddr"] = "127.0.0.1"
            params["port"] = str(self._tunnel.start())
        if self._token is not None:
            params["password"] = self._token()
        return make_conninfo(**params)

    def _relation_info(self, table: TableRef) -> tuple[TableKind, int | None]:
        rows = self._fetch(
            RELATION_INFO_SQL,
            {"schema": table.schema_name, "table": table.name},
            f"find {table.qualified_name}",
        )
        if not rows:
            raise QueryExecutionError(f"Table {table.qualified_name} does not exist.")
        return RELATION_KINDS[rows[0]["relkind"]], rows[0]["row_estimate"]

    def _filter(self, tables: Sequence[TableRef] | None) -> dict[str, Any]:
        return relation_filter(self._include_schemas, tables)

    def _sample_rows(self, cur: psycopg.Cursor, params: dict[str, Any]) -> list[dict]:
        try:
            with cur.connection.transaction():
                cur.execute(
                    SAMPLE_VALUES_SQL, {**params, "max_distinct": SAMPLE_MAX_DISTINCT}
                )
                return cur.fetchall()
        except psycopg.Error as e:
            logger.warning("Skipping column sample values: %s", e)
            return []

    def _fetch(self, query: Query, params: dict[str, Any], action: str) -> list[dict]:
        try:
            with self._read_only(dict_row) as cur:
                return cur.execute(query, params).fetchall()
        except PoolTimeout as e:
            raise DatabaseUnreachableError(str(e)) from e
        except psycopg.Error as e:
            raise QueryExecutionError(f"Could not {action}: {e}") from e

    @contextmanager
    def _read_only(self, row_factory: Any = None) -> Iterator[psycopg.Cursor]:
        with (
            self._pool.connection() as conn,
            conn.transaction(),
            conn.cursor(row_factory=row_factory)
            if row_factory
            else conn.cursor() as cur,
        ):
            cur.execute(
                "SELECT set_config('statement_timeout', %s, true)",
                (str(self._timeout_ms),),
            )
            yield cur


def _connection_problem(error: psycopg.Error) -> str:
    text = " ".join(str(error).split())
    explained = explain_tls_problem(text)
    if explained:
        return explained
    several = " Multiple connection attempts failed"
    if "FATAL:" in text:
        # With several addresses (localhost is 127.0.0.1 and ::1) the server's
        # own reason can be in any attempt; it beats "connection refused".
        reason = text.split("FATAL:", 1)[1].split(" - host:", 1)[0].split(several)[0]
    elif " failed: " in (text := text.split(several)[0]):
        reason = text.split(" failed: ", 1)[-1]
    else:
        reason = text
    reason = reason.strip()
    return reason[:1].upper() + reason[1:] if reason else "Connection failed."


def _make_read_only(conn: psycopg.Connection) -> None:
    conn.read_only = True
    keep_odd_dates(conn)


def _columns(conn: psycopg.Connection, query: str) -> tuple[list[str], list[int]]:
    """The names and types of a query's columns. The server only reads the query for
    this, it does not run it."""
    encoding = conn.info.encoding.replace("ascii", "utf-8")
    # Sent and awaited apart: the calls that do both stop every other thread of this
    # process, also those of an SSH tunnel that the answer has to come through.
    conn.pgconn.send_prepare(b"", query.encode(encoding))
    _answer(conn, encoding)
    conn.pgconn.send_describe_prepared(b"")
    described = _answer(conn, encoding)
    columns = range(described.nfields)
    return (
        [(described.fname(i) or b"").decode(encoding) for i in columns],
        [described.ftype(i) for i in columns],
    )


def _answer(conn: psycopg.Connection, encoding: str) -> PGresult:
    answer = conn.wait(generators.execute(conn.pgconn))[-1]
    if answer.status != ExecStatus.COMMAND_OK:
        raise psycopg.errors.error_from_result(answer, encoding)
    return answer


def _cut_sql(query: str, types: list[int], long: list[int]) -> str:
    """The query, with the server cutting long values: the driver reads a row whole,
    whatever its size. Each of the ``long`` columns is empty when its value is too
    long, and a further column then has the start of it (see ``put_back``)."""
    columns = [f"c{i}" for i in range(len(types))]
    starts = []
    for i in long:
        name = f"q.c{i}"
        value = name if types[i] in {*TEXT_TYPES, BYTEA} else f"{name}::text"
        fits = f"pg_catalog.octet_length({value}) <= {MAX_CELL_BYTES}"
        start = (
            f"pg_catalog.substring({value}, 1, {MAX_CELL_CHARS})"
            if types[i] == BYTEA
            else f'pg_catalog."left"({value}, {MAX_CELL_CHARS})'
        )
        columns[i] = f"CASE WHEN {fits} THEN {name} END"
        starts.append(f"CASE WHEN NOT {fits} THEN {start} END")
    names = ", ".join(f"c{i}" for i in range(len(types)))
    # OFFSET 0 keeps the server from working out each value several times.
    return (
        f"SELECT {', '.join([*columns, *starts])} FROM (\n{query}\n) "
        f"AS q({names}) OFFSET 0"
    )
