"""SQL Server 2017 and later, Azure SQL Database and Azure SQL Managed Instance.

Uses python-tds, a pure-Python driver: nothing to install on the host (no
ODBC driver). TLS is set up by ``tls.py``.

SQL Server has no read-only session setting, so every query runs inside a
transaction that is rolled back afterwards: whatever a query might change is
undone, on top of the query validator and the read-only login an
administrator should give Datalyst.
"""

import logging
import queue
import socket
import threading
import time
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any
from urllib.parse import parse_qs, unquote, urlsplit

import pytds
from OpenSSL import SSL

from datalyst.connectors.answering import no_answer
from datalyst.connectors.cloud_auth import TokenSource, sql_server_token_source
from datalyst.connectors.connection import (
    VERIFYING,
    ConnectionSettings,
    TlsMode,
    TlsSettings,
    explain_tls_problem,
)
from datalyst.connectors.sqlserver import tls
from datalyst.connectors.sqlserver.introspection import (
    MAX_TABLES_PER_QUERY,
    RELATION_INFO_SQL,
    TABLE_KINDS,
    build_fingerprints,
    build_schema,
    columns_sql,
    constraints_sql,
    scope,
    tables_sql,
)
from datalyst.connectors.sqlserver.profiling import (
    containment_sql,
    sample_rows_sql,
    top_values_sql,
)
from datalyst.connectors.sqlserver.validator import SqlServerQueryValidator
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
    TableKind,
    TableRef,
    ValueCount,
)
from datalyst.core.rows import take_rows

DEFAULT_PORT = 1433
DEFAULT_SCHEMA = "dbo"
TIMEOUT_MESSAGE = (
    "Query execution was interrupted: it ran longer than the maximum execution time."
)
# SERVERPROPERTY('ProductMajorVersion') to the product name.
VERSIONS = {14: "2017", 15: "2019", 16: "2022", 17: "2025"}
# SERVERPROPERTY('EngineEdition') of the Azure services.
AZURE_EDITIONS = {5: "Azure SQL Database", 8: "Azure SQL Managed Instance"}

# TLS modes in an address: ours (sslmode=), and the ODBC/JDBC style
# Encrypt= with TrustServerCertificate=.
URL_TRUE = {"yes", "true", "1", "mandatory", "on"}
URL_FALSE = {"no", "false", "0", "optional", "off"}

ERRORS = (pytds.Error, OSError, SSL.Error)
# An idle connection is checked before reuse only after this long; a fresh
# one is trusted, and a dead one fails the query, which drops it.
CHECK_AFTER_IDLE_SECONDS = 30

# python-tds logs every query and packet at INFO: keep its warnings only.
logging.getLogger("pytds").setLevel(logging.WARNING)


@dataclass(frozen=True)
class Connection:
    host: str
    port: int | None  # None: ask the SQL Server Browser for the instance's port
    user: str | None
    password: str | None
    database: str | None
    instance: str | None = None
    tls_mode: TlsMode | None = None
    # The name the certificate must carry, when it isn't the host connected to.
    certificate_host: str | None = None

    @classmethod
    def parse(cls, url: str) -> "Connection":
        parts = urlsplit(url)
        options = {
            k.lower().replace("-", "").replace("_", ""): v[-1]
            for k, v in parse_qs(parts.query).items()
        }
        mode = None
        if named := options.get("sslmode", "").lower():
            try:
                mode = TlsMode(named)
            except ValueError as e:
                raise ConfigurationError(
                    f"Unknown sslmode '{named}'. Use disable, prefer, require, "
                    "verify-ca or verify-full."
                ) from e
        elif encrypt := options.get("encrypt", "").lower():
            trust = options.get("trustservercertificate", "").lower() in URL_TRUE
            if encrypt == "strict":
                raise ConfigurationError(
                    "Encrypt=strict (TDS 8) is not supported yet. Use "
                    "sslmode=verify-full: the connection is encrypted and the "
                    "certificate checked."
                )
            if encrypt in URL_TRUE:
                mode = TlsMode.REQUIRE if trust else TlsMode.VERIFY_FULL
            elif encrypt in URL_FALSE:
                mode = TlsMode.PREFER
            else:
                raise ConfigurationError(
                    f"Unknown Encrypt value '{encrypt}'. Use yes or no."
                )
        user = unquote(parts.username) if parts.username else None
        if user and "\\" in user:
            raise ConfigurationError(
                "Windows (domain) logins are not supported yet. Use a SQL Server "
                "login, or Microsoft Entra ID sign-in for Azure SQL."
            )
        return cls(
            host=parts.hostname or "localhost",
            port=parts.port or (None if options.get("instance") else DEFAULT_PORT),
            user=user,
            password=unquote(parts.password) if parts.password else None,
            database=unquote(parts.path.lstrip("/")) or None,
            instance=options.get("instance") or None,
            tls_mode=mode,
            certificate_host=options.get("hostnameincertificate") or None,
        )


class SqlServerDataSource(DataSource):
    query_language = "T-SQL"
    sql_dialect = "tsql"
    default_schema = DEFAULT_SCHEMA
    text_date_function = (
        "TRY_CONVERT(date, column, <style such as 103 for dd/mm/yyyy, "
        "101 for mm/dd/yyyy, 23 for yyyy-mm-dd>)"
    )
    row_limit_syntax = "TOP (n)"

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
        if connection.ssh and self._target.port is None:
            raise ConfigurationError(
                "Through an SSH tunnel, give the instance's port: the SQL Server "
                "Browser that finds it can't be reached through the tunnel."
            )
        self._token: TokenSource | None = (
            sql_server_token_source(connection.cloud_auth)
            if connection.cloud_auth
            else None
        )
        self._tls_key = self._tls_context(connection)
        self._tunnel = (
            Tunnel(
                connection.ssh,
                self._target.host,
                self._target.port or DEFAULT_PORT,
                timeout_seconds=connect_timeout_seconds,
                learn_host_key=learn_ssh_host_key,
            )
            if connection.ssh
            else None
        )
        self._timeout = timeout_seconds
        self._max_rows = max_rows
        self._connect_timeout = connect_timeout_seconds
        self._schemas = list(include_schemas or [])
        self._server: tuple[int, int] | None = None  # major version, edition
        self._validator = validator or SqlServerQueryValidator(self._target.database)
        self._pool = _Pool(self._connect, pool_max_size, connect_timeout_seconds)

    @property
    def dialect(self) -> str:
        """What the AI model is told it writes for: the product and version
        decide which functions exist (GREATEST, STRING_AGG, DATETRUNC...)."""
        if self._server is None:
            try:
                with self._pool.lease():
                    pass  # connecting reads the version
            except ERRORS:
                return "SQL Server"  # unreachable now; asking will report why
        major, edition = self._server or (0, 0)
        if edition in AZURE_EDITIONS:
            return AZURE_EDITIONS[edition]
        version = VERSIONS.get(major)
        if version is None and major > max(VERSIONS):
            return "SQL Server (2025 or later)"
        return f"SQL Server {version}" if version else "SQL Server"

    def validate(self, query: str) -> str:
        return self._validator.validate(query)

    def check(self) -> None:
        if self._tunnel is not None:
            self._tunnel.check_remote()
        try:
            conn = self._connect()
        except ERRORS as e:
            raise QueryExecutionError(self._message(e)) from e
        _quietly_close(conn)

    @property
    def learned_ssh_host_key(self) -> str | None:
        return self._tunnel.learned_host_key if self._tunnel else None

    def execute(self, query: str) -> QueryResult:
        start = time.perf_counter()
        try:
            with self._pool.lease() as lease:
                cur = lease.connection.cursor()
                try:
                    cur.execute(query)
                    columns = [d[0] for d in cur.description or []]
                    found = iter(cur.fetchone, None) if cur.description else []
                    rows, truncated = take_rows(found, self._max_rows)
                    if truncated:
                        # The rest of the result is still on the wire: drop the
                        # connection rather than read it all.
                        lease.discard()
                finally:
                    lease.finish()
        except ERRORS as e:
            raise query_failed(self._message(e)) from e

        return QueryResult(
            columns=columns,
            rows=rows,
            row_count=len(rows),
            truncated=truncated,
            elapsed_ms=round((time.perf_counter() - start) * 1000, 2),
        )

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
        # SQL Server's statistics are histograms per index or statistics
        # object, read with DBCC; the profile is computed from sampled rows.
        return []

    def sample_rows(self, table: TableRef, limit: int = 100) -> QueryResult:
        kind, row_estimate = self._relation_info(table)
        query, params = sample_rows_sql(table, kind, row_estimate, limit)
        start = time.perf_counter()
        columns, rows = self._run(query, params, f"sample {table.qualified_name}")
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
        if self._tls_key:
            tls.unregister(self._tls_key)

    # Connecting ---------------------------------------------------------------

    def _tls_context(self, connection: ConnectionSettings) -> str | None:
        """The registered TLS context's key, or None for no TLS.

        Without a mode, connections are encrypted without checking the
        certificate: SQL Server always offers TLS (with a certificate it made
        itself when none was installed), and the alternative sends the login
        in the clear. Client certificates don't apply: SQL Server doesn't
        accept them as a sign-in.
        """
        settings = connection.tls or TlsSettings()
        if settings.client_cert or settings.client_key:
            raise ConfigurationError(
                "SQL Server does not sign in with client certificates: remove them "
                "and use a login, or Microsoft Entra ID on Azure SQL."
            )
        mode = settings.mode or self._target.tls_mode
        if mode == TlsMode.DISABLE:
            if connection.cloud_auth:
                raise ConfigurationError(
                    "Cloud sign-in needs TLS: choose a mode other than disable."
                )
            return None
        verify = mode in VERIFYING
        context = tls.build_context(
            verify=verify,
            check_hostname=mode == TlsMode.VERIFY_FULL,
            server_name=self._target.certificate_host or self._target.host,
            ca_pem=settings.ca_cert if verify else None,
        )
        return tls.register(context)

    def _connect(self) -> pytds.Connection:
        target = self._target
        port = target.port
        if port is None:
            port = _instance_port(target.host, target.instance, self._connect_timeout)
        sock = self._open_socket(port)
        tls.clear_problem()
        try:
            conn = pytds.connect(
                # The real host, also through a tunnel: Azure SQL routes by it
                # and the certificate is checked against it.
                dsn=target.host,
                port=port,
                database=target.database,
                user=None if self._token else target.user,
                password=None if self._token else target.password,
                access_token_callable=self._token,
                cafile=self._tls_key,
                validate_host=False,  # done by tls.py, in the handshake
                sock=sock,
                disable_connect_retry=True,
                login_timeout=self._connect_timeout,
                timeout=self._timeout,
                autocommit=False,
                appname="Datalyst",
            )
        except ValueError as e:  # the driver can't read what it was sent
            _quietly_close_socket(sock)
            raise pytds.OperationalError(self._no_answer()) from e
        except TimeoutError as e:
            _quietly_close_socket(sock)
            raise pytds.OperationalError(self._no_answer()) from e
        except BaseException:
            _quietly_close_socket(sock)
            raise
        try:
            with conn.cursor() as cur:
                # Never wait on a lock longer than a query may run, and lose
                # any deadlock rather than the application's own work.
                cur.execute(
                    f"SET LOCK_TIMEOUT {int(self._timeout * 1000)}; "
                    "SET DEADLOCK_PRIORITY LOW; "
                    "SELECT CAST(SERVERPROPERTY('ProductMajorVersion') AS int), "
                    "CAST(SERVERPROPERTY('EngineEdition') AS int)"
                )
                major, edition = cur.fetchone()
            conn.rollback()
            self._server = (int(major or 0), int(edition or 0))
        except BaseException:
            _quietly_close(conn)
            raise
        return conn

    def _no_answer(self) -> str:
        target = self._target
        return no_answer("SQL Server", target.host, target.port or target.instance)

    def _open_socket(self, port: int) -> socket.socket:
        host = self._target.host
        if self._tunnel is not None:
            host, port = "127.0.0.1", self._tunnel.start()
        return socket.create_connection((host, port), self._connect_timeout)

    # Reading ------------------------------------------------------------------

    def _read_catalog(
        self, tables: Sequence[TableRef] | None
    ) -> tuple[list[dict], list[dict], list[dict]]:
        where, params = scope(self._schemas, tables)
        try:
            with self._pool.lease() as lease:
                cur = lease.connection.cursor()
                try:
                    results = []
                    for query, values in (
                        (tables_sql(where), params),
                        (columns_sql(where), params),
                        # Keys and foreign keys are two queries in one.
                        (constraints_sql(where), params * 2),
                    ):
                        cur.execute(query, tuple(values))
                        results.append(_dicts(cur))
                finally:
                    lease.finish()
        except ERRORS as e:
            raise QueryExecutionError(
                f"Could not read schema: {self._message(e)}"
            ) from e
        return results[0], results[1], results[2]

    def _relation_info(self, table: TableRef) -> tuple[TableKind, int | None]:
        rows = self._fetch(
            RELATION_INFO_SQL,
            [table.schema_name, table.name],
            f"find {table.qualified_name}",
        )
        if not rows:
            raise QueryExecutionError(f"Table {table.qualified_name} does not exist.")
        estimate = rows[0]["row_estimate"]
        return TABLE_KINDS[rows[0]["table_type"]], None if estimate is None else int(
            estimate
        )

    def _run(
        self, query: str, params: Sequence[Any], action: str
    ) -> tuple[list[str], list[list]]:
        try:
            with self._pool.lease() as lease:
                cur = lease.connection.cursor()
                try:
                    cur.execute(query, tuple(params))
                    columns = [d[0] for d in cur.description or []]
                    rows = [list(r) for r in cur.fetchall()]
                finally:
                    lease.finish()
        except ERRORS as e:
            raise QueryExecutionError(f"Could not {action}: {self._message(e)}") from e
        return columns, rows

    def _fetch(self, query: str, params: Sequence[Any], action: str) -> list[dict]:
        columns, rows = self._run(query, params, action)
        return [dict(zip(columns, row, strict=True)) for row in rows]

    def _message(self, error: BaseException) -> str:
        problem = tls.take_problem()
        if problem:
            return problem
        if isinstance(error, TimeoutError | socket.timeout):
            return TIMEOUT_MESSAGE
        if isinstance(error, ConnectionRefusedError):
            return (
                f"Could not connect to {self._target.host}: the server refused the "
                "connection. Check the host and port, and that SQL Server accepts "
                "TCP connections."
            )
        if isinstance(error, socket.gaierror):
            return f"Could not find the server '{self._target.host}'."
        if isinstance(error, SSL.Error):
            text = str(error)
            return explain_tls_problem(text) or f"TLS handshake failed: {text}"
        text = _server_text(error)
        explained = explain_tls_problem(text)
        if explained:
            return explained
        text = " ".join(text.split())
        if "encryption" in text.lower() and self._tls_key is None:
            return (
                "The server requires encryption: choose a TLS mode other than disable."
            )
        return text[:1].upper() + text[1:] if text else "Connection failed."


def _server_text(error: BaseException) -> str:
    """Every message the server sent, once each: a failed login says first why
    ("Cannot open database ...") and then only "Login failed"."""
    first = error.args[0] if error.args and isinstance(error.args[0], str) else ""
    text = " ".join((first or str(error)).split())
    half = len(text) // 2
    if len(text) % 2 == 1 and text[:half] == text[half + 1 :]:
        return text[:half]  # the same message twice, as some errors arrive
    return text


def _dicts(cur) -> list[dict]:
    columns = [d[0] for d in cur.description or []]
    return [dict(zip(columns, row, strict=True)) for row in cur.fetchall()]


def _instance_port(host: str, instance: str | None, timeout: float) -> int:
    from pytds.instance_browser_client import resolve_instance_port

    try:
        return resolve_instance_port(
            server=host, port=None, instance=instance or "", timeout=timeout
        )
    except (OSError, pytds.Error, KeyError, ValueError) as e:
        raise QueryExecutionError(
            f"Could not find the port of instance '{instance}' on {host} (the SQL "
            "Server Browser service answers on UDP port 1434). Give the port in "
            "the address instead."
        ) from e


class _Lease:
    def __init__(self, connection: pytds.Connection) -> None:
        self.connection = connection
        self.broken = False

    def discard(self) -> None:
        self.broken = True

    def finish(self) -> None:
        """Undo whatever the query did, and end its transaction."""
        if self.broken:
            return
        try:
            self.connection.rollback()
        except ERRORS:
            self.broken = True


class _Pool:
    """A few reusable connections; each lease ends with a rollback."""

    def __init__(self, connect, size: int, wait_seconds: float) -> None:
        self._connect = connect
        self._wait = wait_seconds
        # Idle connections with the time they were given back.
        self._idle: queue.LifoQueue[tuple[pytds.Connection, float]] = queue.LifoQueue()
        self._slots = threading.BoundedSemaphore(size)
        self._closed = False

    @contextmanager
    def lease(self) -> Iterator[_Lease]:
        if not self._slots.acquire(timeout=self._wait):
            raise pytds.OperationalError(
                "All database connections are busy, try again."
            )
        lease = None
        try:
            lease = _Lease(self._take())
            yield lease
        except (OSError, SSL.Error):
            # The network, a timeout or TLS: the connection is in an unknown state.
            if lease:
                lease.discard()
            raise
        except pytds.Error:
            # A query error. The connection is reused if a rollback works.
            if lease:
                lease.finish()
            raise
        finally:
            if lease:
                self._give_back(lease)
            self._slots.release()

    def close(self) -> None:
        self._closed = True
        while True:
            try:
                _quietly_close(self._idle.get_nowait()[0])
            except queue.Empty:
                return

    def _take(self) -> pytds.Connection:
        while True:
            try:
                conn, returned = self._idle.get_nowait()
            except queue.Empty:
                return self._connect()
            if time.monotonic() - returned < CHECK_AFTER_IDLE_SECONDS or _alive(conn):
                return conn
            _quietly_close(conn)

    def _give_back(self, lease: _Lease) -> None:
        if lease.broken or self._closed:
            _quietly_close(lease.connection)
        else:
            self._idle.put((lease.connection, time.monotonic()))


def _alive(conn: pytds.Connection) -> bool:
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT 1")
            cur.fetchall()
        return True
    except ERRORS:
        return False


def _quietly_close(conn: pytds.Connection) -> None:
    try:
        conn.close()
    except (*ERRORS, AttributeError):
        pass


def _quietly_close_socket(sock: socket.socket) -> None:
    try:
        sock.close()
    except OSError:
        pass
