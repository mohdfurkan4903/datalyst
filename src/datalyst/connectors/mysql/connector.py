import queue
import ssl
import struct
import threading
import time
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any
from urllib.parse import parse_qs, unquote, urlsplit

import pymysql
from pymysql.cursors import Cursor, DictCursor, SSCursor

from datalyst.connectors.answering import no_answer
from datalyst.connectors.cloud_auth import TokenSource, token_source
from datalyst.connectors.connection import (
    ENCRYPTING,
    VERIFYING,
    ConnectionSettings,
    TlsMode,
    TlsSettings,
    explain_tls_problem,
)
from datalyst.connectors.mysql.introspection import (
    RELATION_INFO_SQL,
    TABLE_KINDS,
    build_fingerprints,
    build_schema,
    columns_sql,
    constraints_sql,
    scope,
    tables_sql,
)
from datalyst.connectors.mysql.profiling import (
    containment_sql,
    sample_rows_sql,
    top_values_sql,
)
from datalyst.connectors.mysql.validator import MySQLQueryValidator
from datalyst.connectors.pem_files import PemFiles
from datalyst.connectors.tunnel import Tunnel
from datalyst.core.exceptions import (
    AnswerTooLargeError,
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
    TableKind,
    TableRef,
    ValueCount,
)
from datalyst.core.rows import MAX_READ_BYTES, take_rows

DEFAULT_PORT = 3306
# MySQL's ER_QUERY_TIMEOUT and MariaDB's ER_STATEMENT_TIMEOUT.
TIMEOUT_ERRORS = frozenset({3024, 1969})
READ_TIMEOUT_MARGIN_SECONDS = 10
TIMEOUT_MESSAGE = (
    "Query execution was interrupted: it ran longer than the maximum execution time."
)


# TLS modes in an address: ours, MySQL's (--ssl-mode) and the old ssl=true.
URL_TLS_MODES = {
    **{mode.value: mode for mode in TlsMode},
    "disabled": TlsMode.DISABLE,
    "preferred": TlsMode.PREFER,
    "required": TlsMode.REQUIRE,
    "verify_ca": TlsMode.VERIFY_CA,
    "verify_identity": TlsMode.VERIFY_FULL,
}
URL_TRUE = {"1", "true", "yes", "on", "required"}
URL_FALSE = {"0", "false", "no", "off"}


@dataclass(frozen=True)
class Connection:
    host: str
    port: int
    user: str | None
    password: str | None
    database: str | None
    tls_mode: TlsMode | None = None
    ca_path: str | None = None  # a CA file on this server, from ssl-ca=

    @property
    def ssl(self) -> bool:
        return self.tls_mode in ENCRYPTING

    @classmethod
    def parse(cls, url: str) -> "Connection":
        parts = urlsplit(url)
        options = {
            k.lower().replace("-", "_"): v[-1] for k, v in parse_qs(parts.query).items()
        }
        mode = None
        named = (options.get("ssl_mode") or options.get("sslmode") or "").lower()
        if named:
            if named not in URL_TLS_MODES:
                raise ConfigurationError(
                    f"Unknown ssl-mode '{named}'. Use DISABLED, PREFERRED, REQUIRED, "
                    "VERIFY_CA or VERIFY_IDENTITY."
                )
            mode = URL_TLS_MODES[named]
        elif options.get("ssl", "").lower() in URL_TRUE:
            mode = TlsMode.REQUIRE
        elif options.get("ssl", "").lower() in URL_FALSE:
            mode = TlsMode.DISABLE
        ca_path = options.get("ssl_ca")
        if ca_path and mode is None:
            mode = TlsMode.VERIFY_CA
        return cls(
            host=parts.hostname or "localhost",
            port=parts.port or DEFAULT_PORT,
            user=unquote(parts.username) if parts.username else None,
            password=unquote(parts.password) if parts.password else None,
            database=parts.path.lstrip("/") or None,
            tls_mode=mode,
            ca_path=ca_path,
        )


class _ServerNameContext(ssl.SSLContext):
    """Checks the certificate against the database's real host name even when
    connecting through an SSH tunnel on 127.0.0.1."""

    server_name: str | None = None

    def wrap_socket(self, sock, *args, server_hostname=None, **kwargs):
        name = self.server_name or server_hostname
        return super().wrap_socket(sock, *args, server_hostname=name, **kwargs)


class MySQLDataSource(DataSource):
    """MySQL 8.0+ and MariaDB 10.11+ (MariaDB speaks the same protocol)."""

    query_language = "SQL"
    sql_dialect = "mysql"
    text_date_function = "STR_TO_DATE(column, '<format such as %d/%m/%Y>')"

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
        self._target = Connection.parse(connection.url)
        self._server: str | None = None
        self._files = PemFiles()
        self._tls = self._tls_options(connection)
        self._tunnel = (
            Tunnel(
                connection.ssh,
                self._target.host,
                self._target.port,
                timeout_seconds=connect_timeout_seconds,
                learn_host_key=learn_ssh_host_key,
            )
            if connection.ssh
            else None
        )
        self._token: TokenSource | None = (
            token_source(
                connection.cloud_auth,
                self._target.host,
                self._target.port,
                self._target.user or "",
            )
            if connection.cloud_auth
            else None
        )
        self._timeout_ms = int(timeout_seconds * 1000)
        self._max_rows = max_rows
        self._connect_timeout = connect_timeout_seconds
        self._schemas = list(
            include_schemas
            or ([self._target.database] if self._target.database else [])
        )
        self.default_schema = self._target.database or (
            self._schemas[0] if self._schemas else ""
        )
        self._validator = validator or MySQLQueryValidator()
        self._pool = _Pool(self._connect, pool_max_size, connect_timeout_seconds)

    @property
    def dialect(self) -> str:
        """What the AI model is told it writes for: MariaDB differs from MySQL
        in places (JSON functions, for one), so say which it is."""
        if self._server is None:
            try:
                with self._pool.lease():
                    pass  # connecting reads the server version
            except (pymysql.MySQLError, OSError):
                return "MySQL"  # unreachable now; asking will report why
        return "MariaDB" if is_mariadb(self._server or "") else "MySQL"

    def validate(self, query: str) -> str:
        return self._validator.validate(query)

    def check(self) -> None:
        # A direct connection reports why it failed (wrong password, unknown
        # database); the pool only reports that it timed out.
        if self._tunnel is not None:
            self._tunnel.check_remote()
        try:
            conn = self._connect()
        except pymysql.MySQLError as e:
            raise QueryExecutionError(_message(e)) from e
        conn.close()

    @property
    def learned_ssh_host_key(self) -> str | None:
        """The SSH server's key, when this connection learned it (first test)."""
        return self._tunnel.learned_host_key if self._tunnel else None

    def execute(self, query: str) -> QueryResult:
        start = time.perf_counter()
        try:
            with self._pool.lease() as lease:
                cur = lease.connection.cursor(SSCursor)
                cur.execute(query)
                columns = [d[0] for d in cur.description or []]
                found = iter(cur.fetchone, None) if cur.description else []
                unfinished = True
                try:
                    with lease.connection.small_rows():
                        taken = take_rows(found, self._max_rows)
                    unfinished = taken.more
                finally:
                    if unfinished and cur._result is not None:
                        # The rest of a streamed result would have to be read before
                        # the connection could be reused, so drop the connection.
                        cur._result.unbuffered_active = False  # nothing to finish
                        lease.discard()
        except pymysql.MySQLError as e:
            raise query_failed(_message(e)) from e

        return taken.result(columns, start)

    def get_schema(self) -> DataSchema:
        return DataSchema(tables=self.describe_tables())

    def fingerprints(self) -> list[TableFingerprint]:
        tables, columns, constraints = self._read_catalog(None)
        return build_fingerprints(tables, columns, constraints)

    def describe_tables(self, tables: Sequence[TableRef] | None = None) -> list[Table]:
        if tables is not None and not tables:
            return []
        return build_schema(*self._read_catalog(tables)).tables

    def column_stats(self, table: TableRef) -> list[ColumnStats]:
        # MySQL keeps no per-column statistics the way PostgreSQL does, so the
        # profile is computed from the sampled rows alone.
        return []

    def sample_rows(self, table: TableRef, limit: int = 100) -> QueryResult:
        kind, row_estimate = self._relation_info(table)
        query, params = sample_rows_sql(table, kind, row_estimate, limit)
        return self._fetch_result(query, params, f"sample {table.qualified_name}")

    def top_values(
        self, column: ColumnRef, limit: int = 50, scan_rows: int = 10_000
    ) -> list[ValueCount]:
        query, params = top_values_sql(column, scan_rows, limit)
        rows = self._fetch(query, params, f"read values of {column.qualified_name}")
        return [ValueCount(value=r["value"], count=int(r["count"])) for r in rows]

    def containment(
        self, child: ColumnRef, parent: ColumnRef, sample_size: int = 1000
    ) -> Containment:
        query, params = containment_sql(child, parent, sample_size * 20, sample_size)
        rows = self._fetch(
            query,
            params,
            f"compare {child.qualified_name} with {parent.qualified_name}",
        )
        return Containment(
            sampled=int(rows[0]["sampled"]), matched=int(rows[0]["matched"])
        )

    def close(self) -> None:
        self._pool.close()
        if self._tunnel is not None:
            self._tunnel.close()
        self._files.close()

    def _tls_options(self, connection: ConnectionSettings) -> dict[str, Any]:
        """PyMySQL's TLS arguments. Without a context it uses TLS when the server
        offers it (prefer); with one, TLS is required and the connection fails
        on a server without it."""
        tls = connection.tls or TlsSettings()
        mode = tls.mode or self._target.tls_mode
        if connection.cloud_auth and mode in (None, TlsMode.PREFER):
            mode = TlsMode.REQUIRE  # tokens are sent in clear text: encrypt
        if mode == TlsMode.DISABLE:
            return {"ssl_disabled": True}
        if mode in (None, TlsMode.PREFER) and not tls.client_cert:
            return {}
        context = _ServerNameContext(ssl.PROTOCOL_TLS_CLIENT)
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        if mode in VERIFYING:
            context.verify_mode = ssl.CERT_REQUIRED
            context.check_hostname = mode == TlsMode.VERIFY_FULL
            if tls.ca_cert:
                context.load_verify_locations(cadata=tls.ca_cert)
            elif self._target.ca_path:
                context.load_verify_locations(cafile=self._target.ca_path)
            else:
                context.load_default_certs()
        else:
            context.check_hostname = False
            context.verify_mode = ssl.CERT_NONE
        if tls.client_cert and tls.client_key:
            try:
                context.load_cert_chain(
                    self._files.write("client.pem", tls.client_cert),
                    self._files.write("client.key", tls.client_key),
                )
            except ssl.SSLError as e:
                raise ConfigurationError(
                    f"The client certificate and key don't work together: {e}"
                ) from e
        context.server_name = self._target.host
        return {"ssl": context}

    def _connect(self) -> pymysql.Connection:
        target = self._target
        host, port = target.host, target.port
        if self._tunnel is not None:
            host, port = "127.0.0.1", self._tunnel.start()
        try:
            conn = self._open(host, port)
        except pymysql.MySQLError as e:
            # 2013: it accepted the connection, then said nothing or hung up.
            if e.args and e.args[0] == 2013:
                raise self._no_answer() from e
            raise
        except (AssertionError, IndexError, ValueError, struct.error) as e:
            raise self._no_answer() from e  # it answered, in another language
        try:
            with conn.cursor() as cur:
                cur.execute(timeout_sql(conn.get_server_info(), self._timeout_ms))
            self._server = conn.get_server_info()
        except pymysql.MySQLError:
            # Never hand out a connection without its time limit.
            _quietly_close(conn)
            raise
        # The server stops a slow query itself; this is for one that vanished.
        conn._read_timeout = self._timeout_ms / 1000 + READ_TIMEOUT_MARGIN_SECONDS
        return conn

    def _no_answer(self) -> pymysql.OperationalError:
        target = self._target
        return pymysql.OperationalError(
            2003, no_answer("MySQL or MariaDB", target.host, target.port)
        )

    def _open(self, host: str, port: int) -> pymysql.Connection:
        target = self._target
        return _Connection(
            host=host,
            port=port,
            user=target.user,
            password=self._token() if self._token else target.password,
            database=target.database,
            **self._tls,
            charset="utf8mb4",
            autocommit=True,
            connect_timeout=max(1, int(self._connect_timeout)),
            read_timeout=max(1, self._connect_timeout),
            # Writes fail at the server, whatever the validator lets through.
            # This standard form works on MySQL and on every MariaDB version.
            init_command="SET SESSION TRANSACTION READ ONLY",
        )

    def _read_catalog(
        self, tables: Sequence[TableRef] | None
    ) -> tuple[list[dict], list[dict], list[dict]]:
        where, params = scope(self._schemas, tables)
        try:
            with self._pool.lease() as lease:
                cur = lease.connection.cursor(DictCursor)
                results = []
                for query in (
                    tables_sql(where),
                    columns_sql(where),
                    constraints_sql(where),
                ):
                    cur.execute(query, params)
                    results.append(list(cur.fetchall()))
        except pymysql.MySQLError as e:
            raise QueryExecutionError(f"Could not read schema: {_message(e)}") from e
        return results[0], results[1], results[2]

    def _relation_info(self, table: TableRef) -> tuple[TableKind, int | None]:
        rows = self._fetch(
            RELATION_INFO_SQL,
            [table.schema_name, table.name],
            f"find {table.qualified_name}",
        )
        if not rows or rows[0]["table_type"] not in TABLE_KINDS:
            raise QueryExecutionError(f"Table {table.qualified_name} does not exist.")
        estimate = rows[0]["row_estimate"]
        return TABLE_KINDS[rows[0]["table_type"]], None if estimate is None else int(
            estimate
        )

    def _fetch(self, query: str, params: Sequence[Any], action: str) -> list[dict]:
        try:
            with self._pool.lease() as lease:
                cur = lease.connection.cursor(DictCursor)
                cur.execute(query, params)
                return list(cur.fetchall())
        except pymysql.MySQLError as e:
            raise QueryExecutionError(f"Could not {action}: {_message(e)}") from e

    def _fetch_result(
        self, query: str, params: Sequence[Any], action: str
    ) -> QueryResult:
        start = time.perf_counter()
        try:
            with self._pool.lease() as lease:
                cur: Cursor = lease.connection.cursor()
                cur.execute(query, params)
                columns = [d[0] for d in cur.description or []]
                rows = list(cur.fetchall())
        except pymysql.MySQLError as e:
            raise QueryExecutionError(f"Could not {action}: {_message(e)}") from e
        return QueryResult(
            columns=columns,
            rows=[list(row) for row in rows],
            row_count=len(rows),
            elapsed_ms=round((time.perf_counter() - start) * 1000, 2),
        )


class _Connection(pymysql.Connection):
    """Can refuse a row that is too large while it arrives: the server can't be told
    to cut long values, and the driver would first read all of it."""

    _row_limit: int | None = None
    _row_bytes = 0

    @contextmanager
    def small_rows(self) -> Iterator[None]:
        self._row_limit = MAX_READ_BYTES
        try:
            yield
        finally:
            self._row_limit = None

    def _read_packet(self, *args: Any, **kwargs: Any) -> Any:
        self._row_bytes = 0
        return super()._read_packet(*args, **kwargs)

    def _read_bytes(self, num_bytes: int) -> bytes:
        self._row_bytes += num_bytes
        if self._row_limit is not None and self._row_bytes > self._row_limit:
            raise AnswerTooLargeError
        return super()._read_bytes(num_bytes)


class _Lease:
    def __init__(self, connection: pymysql.Connection) -> None:
        self.connection = connection
        self.broken = False

    def discard(self) -> None:
        self.broken = True


class _Pool:
    """A few reusable connections; PyMySQL ships none of its own."""

    def __init__(self, connect, size: int, wait_seconds: float) -> None:
        self._connect = connect
        self._wait = wait_seconds
        self._idle: queue.LifoQueue[pymysql.Connection] = queue.LifoQueue()
        self._slots = threading.BoundedSemaphore(size)
        self._closed = False

    @contextmanager
    def lease(self) -> Iterator[_Lease]:
        if not self._slots.acquire(timeout=self._wait):
            raise pymysql.err.OperationalError(
                0, "All database connections are busy, try again."
            )
        lease = None
        try:
            lease = _Lease(self._take())
            yield lease
        except (pymysql.err.OperationalError, pymysql.err.InterfaceError):
            if lease:
                lease.discard()
            raise
        finally:
            if lease:
                self._give_back(lease)
            self._slots.release()

    def close(self) -> None:
        self._closed = True
        while True:
            try:
                self._idle.get_nowait().close()
            except queue.Empty:
                return
            except pymysql.MySQLError:
                continue

    def _take(self) -> pymysql.Connection:
        while True:
            try:
                conn = self._idle.get_nowait()
            except queue.Empty:
                return self._connect()
            try:
                conn.ping(reconnect=False)
                return conn
            except pymysql.MySQLError:
                _quietly_close(conn)

    def _give_back(self, lease: _Lease) -> None:
        if lease.broken or self._closed:
            _quietly_close(lease.connection)
        else:
            self._idle.put(lease.connection)


def _quietly_close(conn: pymysql.Connection) -> None:
    try:
        conn.close()
    except pymysql.MySQLError:
        pass


def is_mariadb(server_version: str) -> bool:
    return "mariadb" in server_version.lower()


def timeout_sql(server_version: str, timeout_ms: int) -> str:
    """The per-query time limit: MySQL counts milliseconds in
    ``max_execution_time``; MariaDB counts seconds in ``max_statement_time``."""
    if is_mariadb(server_version):
        return f"SET SESSION max_statement_time = {timeout_ms / 1000:.3f}"
    return f"SET SESSION max_execution_time = {int(timeout_ms)}"


def _message(error: pymysql.MySQLError) -> str:
    if error.args and error.args[0] in TIMEOUT_ERRORS:
        return TIMEOUT_MESSAGE
    text = str(error.args[1]) if len(error.args) > 1 else str(error)
    explained = explain_tls_problem(text)
    if explained:
        return explained
    text = " ".join(text.split())
    return text[:1].upper() + text[1:] if text else "Connection failed."
