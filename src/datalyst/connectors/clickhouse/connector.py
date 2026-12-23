"""ClickHouse 24.3 and later, including ClickHouse Cloud, over its HTTP
interface (port 8123, or 8443 with TLS).

Every query is sent with the ``readonly`` setting, so the server itself refuses
changes as well as reading files, web addresses and other servers, on top of
the query validator and the read-only user an administrator should give
Datalyst.
"""

import ipaddress
import logging
import math
import re
import threading
import time
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any
from urllib.parse import parse_qs, unquote, urlsplit

import urllib3
from clickhouse_connect.driver import Client, create_client
from clickhouse_connect.driver.exceptions import ClickHouseError

from datalyst.connectors.answering import no_answer
from datalyst.connectors.clickhouse.introspection import (
    MAX_TABLES_PER_QUERY,
    build_fingerprints,
    build_schema,
    columns_sql,
    key_columns,
    literal,
    scope,
    tables_sql,
    unwrap,
)
from datalyst.connectors.clickhouse.limits import LimitedPoolManager, one_answer
from datalyst.connectors.clickhouse.profiling import (
    STATS_MAX_ROWS,
    containment_sql,
    is_unique,
    sample_rows_sql,
    stats_sql,
    top_values_sql,
)
from datalyst.connectors.clickhouse.validator import ClickHouseQueryValidator
from datalyst.connectors.connection import (
    ConnectionSettings,
    TlsMode,
    TlsSettings,
    explain_tls_problem,
)
from datalyst.connectors.tls_context import build_context
from datalyst.connectors.tunnel import Tunnel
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
from datalyst.core.rows import MAX_READ_BYTES, Taken, take_rows

logger = logging.getLogger(__name__)

DEFAULT_PORT = 8123
DEFAULT_TLS_PORT = 8443
NATIVE_PORTS = {9000: DEFAULT_PORT, 9440: DEFAULT_TLS_PORT}
CLOUD_HOSTS = (".clickhouse.cloud", ".clickhouse-staging.com")
TIMEOUT_MESSAGE = (
    "Query execution was interrupted: it ran longer than the maximum execution time."
)
ERRORS = (ClickHouseError, urllib3.exceptions.HTTPError, OSError)
READ_TIMEOUT_MARGIN_SECONDS = 5
# ClickHouse differs from standard SQL in ways that give wrong answers without
# an error. These settings undo that.
STANDARD_SQL = {
    # A LEFT JOIN without a match gives NULL, not 0 or ''.
    "join_use_nulls": 1,
    # Tables that keep old versions of a row show only the newest one.
    "final": 1,
    # A plain UNION removes duplicates instead of being refused.
    "union_default_mode": "DISTINCT",
}


@dataclass(frozen=True)
class Address:
    host: str
    port: int
    user: str
    password: str
    database: str | None
    tls_mode: TlsMode | None

    @classmethod
    def parse(cls, url: str, tls: TlsSettings | None = None) -> "Address":
        parts = urlsplit(url)
        options = {k.lower(): v[-1] for k, v in parse_qs(parts.query).items()}
        host = parts.hostname or "localhost"
        if parts.port in NATIVE_PORTS:
            raise ConfigurationError(
                f"Port {parts.port} speaks ClickHouse's native protocol. Use the HTTP "
                f"port instead, usually {NATIVE_PORTS[parts.port]}."
            )
        mode = tls.mode if tls else None
        if mode is None and (named := options.get("sslmode", "").lower()):
            try:
                mode = TlsMode(named)
            except ValueError as e:
                raise ConfigurationError(
                    f"Unknown sslmode '{named}'. Use disable, require, verify-ca or "
                    "verify-full."
                ) from e
        if mode is None and (
            options.get("secure", "").lower() in ("1", "true", "yes")
            or parts.port == DEFAULT_TLS_PORT
            or host.endswith(CLOUD_HOSTS)
            or (tls and (tls.ca_cert or tls.client_cert))
        ):
            mode = TlsMode.VERIFY_FULL
        if mode == TlsMode.PREFER:
            raise ConfigurationError(
                "ClickHouse can't choose whether to encrypt: its encrypted "
                "connections use another port (usually 8443). Choose disable, or "
                "require or a verify mode with that port."
            )
        encrypted = mode not in (None, TlsMode.DISABLE)
        return cls(
            host=host,
            port=parts.port or (DEFAULT_TLS_PORT if encrypted else DEFAULT_PORT),
            user=unquote(parts.username or "default"),
            password=unquote(parts.password or ""),
            database=unquote(parts.path.lstrip("/")) or None,
            tls_mode=mode if encrypted else None,
        )


@dataclass(frozen=True)
class _Relation:
    engine: str
    rows: int | None
    sorting_key: str
    columns: list[dict]

    @property
    def in_parts(self) -> bool:
        return self.engine.endswith("MergeTree")


class ClickHouseDataSource(DataSource):
    query_language = "ClickHouse SQL"
    sql_dialect = "clickhouse"
    text_date_function = "parseDateTimeBestEffortOrNull(column)"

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
        connection = (
            url if isinstance(url, ConnectionSettings) else ConnectionSettings(url=url)
        )
        if connection.cloud_auth:
            raise ConfigurationError(
                "Cloud sign-in is not supported for ClickHouse: use a user name and "
                "password, or a client certificate."
            )
        self._address = Address.parse(connection.url, connection.tls)
        self._tls = (
            build_context(
                connection.tls or TlsSettings(),
                self._address.tls_mode,
                self._address.host,
            )
            if self._address.tls_mode
            else None
        )
        # Without a password, the client certificate is what signs in.
        self._signs_in_by_certificate = bool(
            connection.tls and connection.tls.client_cert and not self._address.password
        )
        self._tunnel = (
            Tunnel(
                connection.ssh,
                self._address.host,
                self._address.port,
                timeout_seconds=connect_timeout_seconds,
                learn_host_key=learn_ssh_host_key,
            )
            if connection.ssh
            else None
        )
        self._timeout = timeout_seconds
        self._max_rows = max_rows
        self._connect_timeout = connect_timeout_seconds
        self._pool_size = pool_max_size
        self._slots = threading.BoundedSemaphore(pool_max_size)
        self._validator = validator or ClickHouseQueryValidator()
        # The database in the address is the one shown, unless others are named.
        self._databases = list(include_schemas or []) or (
            [self._address.database] if self._address.database else []
        )
        self.default_schema = self._address.database or (
            self._databases[0] if len(self._databases) == 1 else "default"
        )
        self._lock = threading.Lock()
        self._client: Client | None = None

    @property
    def dialect(self) -> str:
        """What the AI model is told it writes for, version included."""
        try:
            version = self._connected().server_version
        except (*ERRORS, QueryExecutionError):
            return "ClickHouse"
        return f"ClickHouse {'.'.join(version.split('.')[:2])}"

    def validate(self, query: str) -> str:
        return self._validator.validate(query)

    def check(self) -> None:
        if self._tunnel is not None:
            self._tunnel.check_remote()
        try:
            self._read("SELECT 1", None)
        except ERRORS as e:
            message = self._message(e)
            if message == TIMEOUT_MESSAGE:
                message = no_answer(
                    "ClickHouse", self._address.host, self._address.port
                )
            raise QueryExecutionError(message) from e

    @property
    def learned_ssh_host_key(self) -> str | None:
        return self._tunnel.learned_host_key if self._tunnel else None

    def execute(self, query: str) -> QueryResult:
        start = time.perf_counter()
        try:
            columns, taken = self._read(
                query,
                self._max_rows,
                small=True,
                # Otherwise a sorted answer comes in blocks of 65,000 rows.
                limit=self._max_rows + 1,
            )
        except ERRORS as e:
            raise query_failed(self._message(e)) from e
        return taken.result(columns, start)

    def get_schema(self) -> DataSchema:
        return DataSchema(tables=self.describe_tables())

    def fingerprints(self) -> list[TableFingerprint]:
        return build_fingerprints(*self._read_catalog(None))

    def describe_tables(self, tables: Sequence[TableRef] | None = None) -> list[Table]:
        if tables is None:
            return build_schema(*self._read_catalog(None)).tables
        found: list[Table] = []
        for start in range(0, len(tables), MAX_TABLES_PER_QUERY):
            batch = tables[start : start + MAX_TABLES_PER_QUERY]
            found += build_schema(*self._read_catalog(batch)).tables
        return found

    def column_stats(self, table: TableRef) -> list[ColumnStats]:
        """ClickHouse keeps no statistics but counts quickly, and without
        declared keys, knowing which columns are unique is what makes joins
        findable. Of a very big table only the columns it is sorted by, and its
        dates, are read."""
        # The profiler decides what a type is; imported here as it is the only
        # thing a connector needs from there.
        from datalyst.enrichment.profiler import type_family

        relation = self._relation(table)
        if relation is None or not relation.rows:
            return []
        names = [c["name"] for c in relation.columns]
        sorted_by = key_columns(relation.sorting_key, names)
        wanted = []
        for column in relation.columns:
            family = type_family(unwrap(column["type"])[0])
            if column["default_kind"] == "ALIAS" or family == "other":
                continue
            distinct = family in ("integer", "text", "uuid")
            spread = family in ("integer", "decimal", "temporal")
            if relation.rows > STATS_MAX_ROWS and not (
                column["name"] in sorted_by or family == "temporal"
            ):
                continue
            wanted.append((column["name"], distinct, spread))
        if not wanted:
            return []
        try:
            [row] = _dicts(*self._read(stats_sql(table, wanted), None))
        except ERRORS as e:  # too slow or too big: the sampled rows have to do
            logger.info("No counts for %s: %s", table.qualified_name, self._message(e))
            return []
        total = row["dl_total"]
        found = []
        for i, (name, _, _) in enumerate(wanted):
            distinct = row.get(f"dl_uniq_{i}")
            if distinct is not None and is_unique(distinct, total):
                # Rows are counted before old versions are merged away.
                distinct = relation.rows
            low, high = row.get(f"dl_low_{i}"), row.get(f"dl_high_{i}")
            found.append(
                ColumnStats(
                    column=name,
                    null_fraction=round(row[f"dl_nulls_{i}"] / total, 4)
                    if total
                    else None,
                    distinct=distinct,
                    histogram_bounds=[low, high] if low and high else [],
                )
            )
        return found

    def sample_rows(self, table: TableRef, limit: int = 100) -> QueryResult:
        relation = self._relation(table)
        if relation is None:
            raise QueryExecutionError(f"Table {table.qualified_name} does not exist.")
        # Half-finished aggregates are binary data, not values.
        names = [
            c["name"]
            for c in relation.columns
            if not c["type"].startswith("AggregateFunction")
        ]
        start = time.perf_counter()
        columns, rows = [], []
        if names:
            query = sample_rows_sql(
                table, names, relation.rows, limit, relation.in_parts
            )
            columns, (rows, *_) = self._look(
                query, limit, f"sample {table.qualified_name}", final=0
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
        action = f"read values of {column.qualified_name}"
        relation = self._relation(column.table)
        rows, in_parts = (
            (relation.rows, relation.in_parts) if relation else (None, False)
        )
        query = top_values_sql(column, rows, in_parts, scan_rows, limit)
        return [
            ValueCount(value=value, count=count)
            for value, count in self._look(query, None, action)[1].rows
        ]

    def containment(
        self, child: ColumnRef, parent: ColumnRef, sample_size: int = 1000
    ) -> Containment:
        action = f"compare {child.qualified_name} with {parent.qualified_name}"
        relation = self._relation(child.table)
        rows, in_parts = (
            (relation.rows, relation.in_parts) if relation else (None, False)
        )
        query = containment_sql(
            child, parent, rows, in_parts, sample_size * 20, sample_size
        )
        [[sampled, matched]] = self._look(query, None, action)[1].rows
        return Containment(sampled=sampled, matched=matched)

    def close(self) -> None:
        with self._lock:
            client, self._client = self._client, None
        if client is not None:
            client.http.clear()
        if self._tunnel is not None:
            self._tunnel.close()

    # Connecting ---------------------------------------------------------------

    def _connected(self) -> Client:
        with self._lock:
            if self._client is None:
                self._client = self._connect()
            return self._client

    def _connect(self) -> Client:
        address = self._address
        host, port = address.host, address.port
        if self._tunnel is not None:
            host, port = "127.0.0.1", self._tunnel.start()
        tls = (
            {"ssl_context": self._tls, "assert_hostname": False} if self._tls else {}
        )  # the TLS context checks the name
        reading = math.ceil(self._timeout) + READ_TIMEOUT_MARGIN_SECONDS
        client = create_client(
            interface="https" if self._tls else "http",
            host=host,
            port=port,
            username=address.user,
            password=address.password,
            database=self.default_schema,
            connect_timeout=math.ceil(self._connect_timeout),
            # While connecting; longer than for others, as a ClickHouse Cloud
            # service that was asleep first has to wake up.
            send_receive_timeout=min(reading, 3 * math.ceil(self._connect_timeout)),
            client_name="Datalyst",
            # A session runs one query at a time.
            autogenerate_session_id=False,
            # Only tells the driver how to sign in: the context holds the files.
            client_cert="uploaded" if self._signs_in_by_certificate else None,
            # Its size could otherwise only be known after unpacking it.
            compress=False,
            pool_mgr=LimitedPoolManager(
                num_pools=1, maxsize=self._pool_size, retries=False, **tls
            ),
        )
        client.timeout = urllib3.Timeout(
            connect=math.ceil(self._connect_timeout), read=reading
        )
        wanted = {
            "readonly": 1,
            "max_execution_time": math.ceil(self._timeout),
            # Stop working on a query nobody reads the answer of.
            "cancel_http_readonly_queries_on_client_close": 1,
            **STANDARD_SQL,
        }
        for name, value in wanted.items():
            if _may_set(client, name):
                client.set_client_setting(name, value)
        return client

    # Reading ------------------------------------------------------------------

    def _read(
        self, query: str, most: int | None, *, small: bool = False, **settings: Any
    ) -> tuple[list[str], Taken]:
        """``small`` stops at an answer that is too large to hold."""
        if not self._slots.acquire(timeout=self._connect_timeout):
            raise TimeoutError("All database connections are busy, try again.")
        try:
            client = self._connected()
            # Only what the user may change, as when connecting.
            allowed = {k: v for k, v in settings.items() if _may_set(client, k)}
            columns, taken = _stream(client, query, most, allowed, small)
            if not columns:
                # An empty answer comes without its columns' names.
                allowed.pop("limit", None)
                described = _stream(
                    client, f"DESCRIBE TABLE ({query}\n)", None, allowed
                )
                columns = [row[0] for row in described[1].rows]
            return columns, taken
        finally:
            self._slots.release()

    def _look(
        self, query: str, limit: int | None, action: str, **settings: Any
    ) -> tuple[list[str], Taken]:
        try:
            return self._read(query, limit, **settings)
        except ERRORS as e:
            raise QueryExecutionError(f"Could not {action}: {self._message(e)}") from e

    def _read_catalog(self, tables: Sequence[TableRef] | None) -> list[list[dict]]:
        return [
            _dicts(*self._look(sql(where), None, "read schema"))
            for sql, where in (
                (tables_sql, scope("name", self._databases, tables)),
                (columns_sql, scope("table", self._databases, tables)),
            )
        ]

    def _relation(self, table: TableRef) -> _Relation | None:
        where = scope("name", [table.schema_name], [table])
        found = _dicts(
            *self._look(tables_sql(where), None, f"find {table.qualified_name}")
        )
        if not found:
            return None
        columns = columns_sql(
            f"database = {literal(table.schema_name)} AND table = {literal(table.name)}"
        )
        return _Relation(
            engine=found[0]["engine"],
            rows=found[0]["total_rows"],
            sorting_key=found[0]["sorting_key"],
            columns=_dicts(*self._look(columns, None, f"find {table.qualified_name}")),
        )

    def _message(self, error: BaseException) -> str:
        address = self._address
        where = f"{address.host}:{address.port}"
        code, text = _server_text(error)
        if code in (159, 160) or "Read timed out" in text:
            return TIMEOUT_MESSAGE
        if code in (192, 193, 194, 516):
            return "Login failed: the user name or password is wrong."
        if code == 81:
            return f"The server {where} has no database '{self.default_schema}'."
        # Worded like the other databases, so a changed schema is recognised.
        if code == 60:
            named = re.search(r"(?:identifier|Table) [`'\"]?([^\s`'\"]+)", text)
            return f"relation {named[1] if named else ''} does not exist. {text}"
        if code in (10, 16, 47):
            named = re.search(r"(?:identifier|columns)[:s]* [`'\"]?([^\s`'\"]+)", text)
            return f"column {named[1] if named else ''} does not exist. {text}"
        if code == 241:
            return f"The query needs more memory than the server allows. {text}"
        if code is not None:
            return text
        if "AggregateFunction" in text:
            return (
                "This column holds half-finished aggregates, not values. Finish them "
                "with the matching -Merge function, such as countMerge(column)."
            )
        if explained := explain_tls_problem(text):
            return explained
        if "NameResolutionError" in text or "Failed to resolve" in text:
            return f"Could not find the server '{address.host}'."
        hint = (
            "Check the port: encrypted connections use their own, usually 8443."
            if self._tls
            else "Check the host and port, and whether this port needs TLS."
        )
        if "Connection refused" in text:
            text = "connection refused"
        return f"Could not connect to {where}: {text.rstrip('.')}. {hint}"


def _may_set(client: Client, name: str) -> bool:
    """A user who is read-only already may not change any setting."""
    known = client.server_settings.get(name)
    return known is not None and not known.readonly


def _stream(
    client: Client,
    query: str,
    limit: int | None,
    settings: dict[str, Any],
    small: bool = False,
) -> tuple[list[str], Taken]:
    with (
        one_answer(MAX_READ_BYTES if small else None) as answer,
        client.query_row_block_stream(
            query, settings=settings, query_formats={"FixedString": "string"}
        ) as stream,
    ):
        columns = list(stream.source.column_names)
        found = ([_plain(value) for value in row] for block in stream for row in block)
        taken = take_rows(answer.checked(found), limit) if limit else Taken([*found])
        answer.finish()
    return columns, taken


def _server_text(error: BaseException) -> tuple[int | None, str]:
    """ClickHouse's error number and its text, without the driver's own words
    around it and the server's version."""
    text = " ".join(str(error).split())
    found = re.search(r"Code: (\d+)\. DB::Exception: (.*)", text)
    if not found:
        return None, text or type(error).__name__
    message = re.sub(r"\s*\(version [^()]*(\([^()]*\))?\s*\).*$", "", found[2])
    return int(found[1]), message


def _dicts(columns: list[str], taken: Taken) -> list[dict]:
    return [dict(zip(columns, row, strict=True)) for row in taken.rows]


def _plain(value: Any) -> Any:
    if isinstance(value, uuid.UUID | ipaddress.IPv4Address | ipaddress.IPv6Address):
        return str(value)
    if isinstance(value, dict):  # Map, JSON and named Tuple columns
        return {str(k): _plain(v) for k, v in value.items()}
    if isinstance(value, list | tuple | set):
        return [_plain(v) for v in value]
    return value
