"""Oracle Database 12.1 and later, including Oracle Autonomous Database and
Oracle on Amazon RDS.

Uses python-oracledb in its "thin" mode, which needs no Oracle Client on the
host. Every query runs in a READ ONLY transaction, so the database itself
refuses changes, on top of the query validator and the read-only user an
administrator should give Datalyst.
"""

import queue
import re
import socket
import threading
import time
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from decimal import Decimal
from functools import partial
from typing import Any
from urllib.parse import parse_qs, unquote, urlsplit

import oracledb

from datalyst.connectors.answering import no_answer, within
from datalyst.connectors.connection import (
    ConnectionSettings,
    TlsMode,
    TlsSettings,
    explain_tls_problem,
)
from datalyst.connectors.oracle.introspection import (
    COLUMN_TYPE_SQL,
    MAX_TABLES_PER_QUERY,
    RELATION_INFO_SQL,
    build_fingerprints,
    build_schema,
    columns_sql,
    constraints_sql,
    schema_name,
    scope,
    tables_sql,
)
from datalyst.connectors.oracle.profiling import (
    containment_sql,
    head_sql,
    quote,
    sample_rows_sql,
    top_values_sql,
)
from datalyst.connectors.oracle.validator import OracleQueryValidator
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
from datalyst.core.rows import MAX_CELL_CHARS, Taken, put_back, take_rows

DEFAULT_PORT = 1521
DEFAULT_TLS_PORT = 2484
TIMEOUT_MESSAGE = (
    "Query execution was interrupted: it ran longer than the maximum execution time."
)
VERSIONS = {12: "12c", 18: "18c", 19: "19c", 21: "21c", 23: "23ai"}
ERRORS = (oracledb.Error, OSError)
# An idle connection is checked before reuse only after this long.
CHECK_AFTER_IDLE_SECONDS = 30
# Dates written as text compare correctly whatever the server's language is.
SESSION_SQL = (
    "ALTER SESSION SET NLS_DATE_FORMAT = 'YYYY-MM-DD HH24:MI:SS' "
    "NLS_TIMESTAMP_FORMAT = 'YYYY-MM-DD HH24:MI:SS.FF' "
    "NLS_NUMERIC_CHARACTERS = '.,'"
)
# A read-only transaction can't read a table created or altered in the last few
# seconds (ORA-01466: Oracle matches times to changes in steps of 3 seconds).
CHANGED_TABLE_WAITS = (1, 2, 2)
# Listing a server's tables can take longer than a question may: some versions'
# dictionary views are slow until their first use.
CATALOG_TIMEOUT_SECONDS = 120
_STARTS_A_QUERY = re.compile(
    r"(?:\s|--[^\n]*\n|/\*.*?\*/|\()*(select|with)\b", re.IGNORECASE | re.DOTALL
)


@dataclass(frozen=True)
class Address:
    host: str
    port: int
    user: str
    password: str | None
    service: str | None
    sid: str | None
    tls_mode: TlsMode | None

    @classmethod
    def parse(cls, url: str) -> "Address":
        parts = urlsplit(url)
        options = {
            k.lower().replace("-", "_"): v[-1] for k, v in parse_qs(parts.query).items()
        }
        mode = None
        if named := options.get("sslmode", "").lower():
            try:
                mode = TlsMode(named)
            except ValueError as e:
                raise ConfigurationError(
                    f"Unknown sslmode '{named}'. Use disable, require, verify-ca or "
                    "verify-full."
                ) from e
        elif options.get("protocol", "").lower() == "tcps":
            mode = TlsMode.VERIFY_FULL
        service = unquote(parts.path.lstrip("/")) or options.get("service_name")
        sid = options.get("sid")
        if not service and not sid:
            raise ConfigurationError(
                "Give the service name, as in oracle://user:password@host:1521/ORCLPDB1 "
                "(or ?sid=ORCL for a database reached by its SID)."
            )
        if not parts.username:
            raise ConfigurationError("Give the user to sign in to Oracle with.")
        return cls(
            host=parts.hostname or "localhost",
            port=parts.port or (DEFAULT_TLS_PORT if _encrypts(mode) else DEFAULT_PORT),
            user=unquote(parts.username),
            password=unquote(parts.password) if parts.password else None,
            service=None if sid else service,
            sid=sid,
            tls_mode=mode,
        )


def _encrypts(mode: TlsMode | None) -> bool:
    return mode not in (None, TlsMode.DISABLE)


LOB_TYPES = (oracledb.DB_TYPE_CLOB, oracledb.DB_TYPE_NCLOB, oracledb.DB_TYPE_BLOB)
# Types whose values can be long: the driver holds this many rows of them at a time.
LONG_TYPES = (
    *LOB_TYPES,
    oracledb.DB_TYPE_JSON,
    oracledb.DB_TYPE_LONG,
    oracledb.DB_TYPE_LONG_RAW,
    oracledb.DB_TYPE_XMLTYPE,
)
LONG_ROWS_AT_A_TIME = 50
BLOB_START_BYTES = 2000  # as much as a query can give of one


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
        connection = (
            url if isinstance(url, ConnectionSettings) else ConnectionSettings(url=url)
        )
        if connection.cloud_auth:
            raise ConfigurationError(
                "Cloud sign-in is not supported for Oracle: use a user name and "
                "password. (Amazon RDS has no IAM sign-in for Oracle.)"
            )
        self._address = Address.parse(connection.url)
        self._tls = self._tls_context(connection.tls)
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
        self._schemas = list(include_schemas or [])
        self._version: str | None = None
        self._validator = validator or OracleQueryValidator()
        self._pool = _Pool(self._connect, pool_max_size, connect_timeout_seconds)
        # Unqualified names mean the one schema shown, else the user's own.
        self.default_schema = schema_name(
            self._schemas[0] if len(self._schemas) == 1 else self._address.user
        )

    @property
    def dialect(self) -> str:
        """What the AI model is told it writes for, version included."""
        if self._version is None:
            try:
                with self._pool.lease():
                    pass  # connecting reads the version
            except ERRORS:
                return "Oracle Database"
        return f"Oracle Database {_product(self._version or '')}".strip()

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
        if not _STARTS_A_QUERY.match(query):
            raise QueryExecutionError("Only SELECT queries can be run.")
        start = time.perf_counter()
        try:
            columns, taken = self._read(query, None, self._max_rows, cut=True)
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
        # Oracle keeps its statistics' values in an internal raw format; the
        # profile is computed from sampled rows instead.
        return []

    def sample_rows(self, table: TableRef, limit: int = 100) -> QueryResult:
        info = self._fetch(
            RELATION_INFO_SQL,
            {"s": table.schema_name, "t": table.name},
            f"find {table.qualified_name}",
        )
        if not info:
            raise QueryExecutionError(f"Table {table.qualified_name} does not exist.")
        start = time.perf_counter()
        columns: list[str] = []
        rows: list[list] = []
        if info[0]["table_type"] == "TABLE":
            estimate = info[0]["row_estimate"]
            try:
                for widen in (1, 10, 100):
                    query = sample_rows_sql(
                        table, estimate and int(estimate), limit, widen
                    )
                    columns, (rows, *_) = self._read(query, None, limit)
                    if len(rows) >= limit or "SAMPLE" not in query:
                        break
            except oracledb.DatabaseError:
                rows = []  # a table that can't be sorted; read its first rows
        if not rows:
            try:
                columns, (rows, *_) = self._read(head_sql(table), None, limit)
            except ERRORS as e:
                raise QueryExecutionError(
                    f"Could not sample {table.qualified_name}: {self._message(e)}"
                ) from e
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
        table = column.table
        types = self._fetch(
            COLUMN_TYPE_SQL,
            {"s": table.schema_name, "t": table.name, "c": column.column},
            action,
        )
        data_type = types[0]["data_type"] if types else ""
        rows = self._fetch(
            top_values_sql(column, data_type, scan_rows, limit), None, action
        )
        return [ValueCount(value=r["value"], count=int(r["count"])) for r in rows]

    def containment(
        self, child: ColumnRef, parent: ColumnRef, sample_size: int = 1000
    ) -> Containment:
        [row] = self._fetch(
            containment_sql(child, parent, sample_size * 20, sample_size),
            None,
            f"compare {child.qualified_name} with {parent.qualified_name}",
        )
        return Containment(sampled=int(row["sampled"]), matched=int(row["matched"]))

    def close(self) -> None:
        self._pool.close()
        if self._tunnel is not None:
            self._tunnel.close()

    # Connecting ---------------------------------------------------------------

    def _tls_context(self, settings: TlsSettings | None):
        settings = settings or TlsSettings()
        mode = settings.mode or self._address.tls_mode
        if mode is None and (settings.ca_cert or settings.client_cert):
            mode = TlsMode.VERIFY_FULL
        if mode == TlsMode.PREFER:
            raise ConfigurationError(
                "Oracle can't choose whether to encrypt: its encrypted connections "
                "use another port (usually 2484). Choose disable, or require or a "
                "verify mode with that port."
            )
        if not _encrypts(mode):
            return None
        return build_context(settings, mode, self._address.host)

    def _connect(self) -> oracledb.Connection:
        address = self._address
        host, port = address.host, address.port
        if self._tunnel is not None:
            host, port = "127.0.0.1", self._tunnel.start()
        opening = partial(
            oracledb.connect,
            user=quote(address.user)
            if address.user != address.user.lower()
            else address.user,
            password=address.password or "",
            host=host,
            port=port,
            service_name=address.service,
            sid=address.sid,
            protocol="tcps" if self._tls else "tcp",
            ssl_context=self._tls,
            ssl_server_dn_match=False,  # done by the TLS context
            tcp_connect_timeout=self._connect_timeout,
            retry_count=0,
            program="Datalyst",
        )
        try:
            # The driver limits reaching the server, not waiting for its answer.
            conn = within(2 * self._connect_timeout, opening, _quietly_close)
        except TimeoutError as e:
            raise oracledb.OperationalError(
                no_answer("Oracle", address.host, address.port)
            ) from e
        try:
            conn.call_timeout = int(self._timeout * 1000)
            self._version = conn.version
            with conn.cursor() as cur:
                cur.execute(SESSION_SQL)
                if len(self._schemas) == 1:
                    cur.execute(
                        f"ALTER SESSION SET CURRENT_SCHEMA = {quote(self.default_schema)}"
                    )
        except BaseException:
            _quietly_close(conn)
            raise
        return conn

    # Reading ------------------------------------------------------------------

    def _read(
        self, query: str, params: dict | None, limit: int | None, *, cut: bool = False
    ) -> tuple[list[str], Taken]:
        for wait in (*CHANGED_TABLE_WAITS, None):
            try:
                with self._pool.lease() as conn, conn.cursor() as cur:
                    return _run(cur, query, params, limit, cut)
            except oracledb.DatabaseError as e:
                if wait is None or _server_text(e)[0] != "ORA-01466":
                    raise
            time.sleep(wait)
        raise AssertionError("unreachable")

    def _read_catalog(self, tables: Sequence[TableRef] | None) -> list[list[dict]]:
        where, params = scope("t", self._schemas, tables)
        results = []
        try:
            with self._pool.lease() as conn, conn.cursor() as cur:
                usual = conn.call_timeout
                conn.call_timeout = max(usual, CATALOG_TIMEOUT_SECONDS * 1000)
                try:
                    for sql in (tables_sql, columns_sql, constraints_sql):
                        results.append(_dicts(*_run(cur, sql(where), params, None)))
                finally:
                    conn.call_timeout = usual
        except ERRORS as e:
            raise QueryExecutionError(
                f"Could not read schema: {self._message(e)}"
            ) from e
        return results

    def _fetch(self, query: str, params: dict | None, action: str) -> list[dict]:
        try:
            return _dicts(*self._read(query, params, None))
        except ERRORS as e:
            raise QueryExecutionError(f"Could not {action}: {self._message(e)}") from e

    def _message(self, error: BaseException) -> str:
        code, text = _server_text(error)
        where = f"{self._address.host}:{self._address.port}"
        # Older servers (18c) don't answer the request to stop, so the driver
        # gives up on the connection as well.
        gave_up = "recovering from previous socket timeout" in text
        if gave_up or code in ("DPY-4024", "ORA-01013", "ORA-03156"):
            return TIMEOUT_MESSAGE
        if code == "ORA-01017":
            return "Login failed: the user name or password is wrong."
        if code == "ORA-28000":
            return "Login failed: the account is locked."
        if code == "ORA-28001":
            return "Login failed: the password has expired."
        if isinstance(error, socket.gaierror):
            return f"Could not find the server '{self._address.host}'."
        if "is not registered with the listener" in text:
            name = self._address.service or self._address.sid
            return f"The server {where} does not know the database '{name}'."
        if code in ("DPY-3015", "DPY-4015") or "password verifier" in text:
            return (
                "This user's password is stored in an old format the driver can't "
                "use. Set the password again on the server."
            )
        if code == "DPY-3010":
            return "This Oracle version is too old: 12.1 or later is needed."
        # Worded like the other databases, so a changed schema is recognised.
        if code == "ORA-00942":
            named = re.search(r'"[^"]+"(?:\."[^"]+")?', text)
            return (
                f"relation {named.group() if named else 'or view'} does not exist, or "
                "the user may not read it. Names in mixed case need double quotes."
            )
        if code == "ORA-00904":
            return f"column {text.split(':')[0]} does not exist"
        if explained := explain_tls_problem(text):
            return explained
        if code in ("DPY-6005", "DPY-6000", "DPY-4011", "DPY-6010"):
            hint = (
                "Check the port: encrypted connections use their own, usually 2484."
                if self._tls
                else "Check the host and port, and whether this port needs TLS."
            )
            text = re.sub(
                r"^cannot connect to database \(CONNECTION_ID=.*?\)\.\s*", "", text
            )
            return f"Could not connect to {where}: {text.rstrip('.')}. {hint}"
        return f"{text} ({code})" if code else text


def _server_text(error: BaseException) -> tuple[str, str]:
    """The error's code and its text, without the code and the help link."""
    details = error.args[0] if error.args else None
    code = getattr(details, "full_code", "") or ""
    text = str(getattr(details, "message", None) or error)
    text = " ".join(
        line for line in text.splitlines() if not line.startswith("Help:")
    ).strip()
    return code, text.removeprefix(f"{code}:").strip() or type(error).__name__


def _run(
    cur: oracledb.Cursor,
    query: str,
    params: dict | None,
    limit: int | None,
    cut: bool = False,
) -> tuple[list[str], Taken]:
    """``cut`` has the server cut long values, which the driver would read whole."""
    # One more, to see whether there is more without another round trip.
    cur.arraysize = min(limit + 1 if limit else 1000, 1000)
    described, long = None, []
    if cut:
        cur.parse(query)
        described = cur.description or []
        long = [i for i, d in enumerate(described) if d[1] in LOB_TYPES]
        if any(d[1] in LONG_TYPES for d in described):
            cur.arraysize = min(cur.arraysize, LONG_ROWS_AT_A_TIME)
        if long:
            query = _cut_sql(query, [d[1] for d in described], long)
    cur.prefetchrows = cur.arraysize + 1
    # LOBs as plain text and bytes; numbers without losing digits.
    cur.execute(query, params, fetch_lobs=False, fetch_decimals=True)
    described = described or cur.description or []
    whole = [
        d[1] is oracledb.DB_TYPE_NUMBER and not (d[5] and d[5] > 0) for d in described
    ]
    taken = (
        take_rows(put_back(cur, long, len(described)), limit)
        if limit
        else Taken(cur.fetchall())
    )
    rows = [
        [_plain(value, integer) for value, integer in zip(row, whole, strict=True)]
        for row in taken.rows
    ]
    return [d[0] for d in described], taken._replace(rows=rows)


def _cut_sql(query: str, types: list[Any], long: list[int]) -> str:
    """Each of the ``long`` columns is empty when its value is too long, and a further
    column then has the start of it (see ``put_back``)."""
    columns = [f"c{i}" for i in range(len(types))]
    starts = []
    for i in long:
        size = f"SYS.DBMS_LOB.GETLENGTH(c{i})"
        columns[i] = f"CASE WHEN {size} <= {MAX_CELL_CHARS} THEN c{i} END"
        start = (
            f"SYS.DBMS_LOB.SUBSTR(c{i}, {BLOB_START_BYTES}, 1)"
            if types[i] is oracledb.DB_TYPE_BLOB
            else f"SUBSTR(c{i}, 1, {MAX_CELL_CHARS})"
        )
        starts.append(f"CASE WHEN {size} > {MAX_CELL_CHARS} THEN {start} END")
    names = ", ".join(f"c{i}" for i in range(len(types)))
    # Named this way as the query can have two columns of the same name.
    return (
        f"WITH q ({names}) AS (\n{query}\n) "
        f"SELECT {', '.join([*columns, *starts])} FROM q"
    )


def _dicts(columns: list[str], taken: Taken) -> list[dict]:
    names = [c.lower() for c in columns]
    return [dict(zip(names, row, strict=True)) for row in taken.rows]


def _plain(value: Any, integer: bool) -> Any:
    if isinstance(value, Decimal):
        if integer and value.is_finite() and value == value.to_integral_value():
            return int(value)
        return value
    if isinstance(value, oracledb.LOB):  # BFILE: a file on the server, left unread
        return "(file)"
    if value is None or isinstance(value, str | int | float | bytes):
        return value
    if isinstance(value, dict):  # JSON columns
        return {k: _json_number(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_json_number(v) for v in value]
    if isinstance(value, oracledb.IntervalYM):
        return f"{value.years} years {value.months} months"
    if type(value).__module__ in ("datetime", "builtins"):
        return value
    if hasattr(value, "tolist"):  # VECTOR columns
        return value.tolist()
    return str(value)  # object types


def _json_number(value: Any) -> Any:
    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() else float(value)
    return _plain(value, False)


def _product(version: str) -> str:
    """The product name for a version such as 19.3.0.0.0."""
    major, minor = [*(int(p) for p in version.split(".")[:2] if p.isdigit()), 0, 0][:2]
    if major == 23 and minor >= 26:
        return f"{minor}ai"
    return VERSIONS.get(major, "")


class _Pool:
    """A few reusable connections, each lent for one read-only transaction."""

    def __init__(self, connect, size: int, wait_seconds: float) -> None:
        self._connect = connect
        self._wait = wait_seconds
        self._idle: queue.LifoQueue[tuple[oracledb.Connection, float]] = (
            queue.LifoQueue()
        )
        self._slots = threading.BoundedSemaphore(size)
        self._closed = False

    @contextmanager
    def lease(self) -> Iterator[oracledb.Connection]:
        if not self._slots.acquire(timeout=self._wait):
            raise oracledb.OperationalError(
                "All database connections are busy, try again."
            )
        conn = None
        try:
            conn = self._take()
            with conn.cursor() as cur:
                cur.execute("SET TRANSACTION READ ONLY")
            yield conn
        finally:
            if conn is not None:
                self._give_back(conn)
            self._slots.release()

    def close(self) -> None:
        self._closed = True
        while True:
            try:
                _quietly_close(self._idle.get_nowait()[0])
            except queue.Empty:
                return

    def _take(self) -> oracledb.Connection:
        while True:
            try:
                conn, returned = self._idle.get_nowait()
            except queue.Empty:
                return self._connect()
            if time.monotonic() - returned < CHECK_AFTER_IDLE_SECONDS or _alive(conn):
                return conn
            _quietly_close(conn)

    def _give_back(self, conn: oracledb.Connection) -> None:
        try:
            conn.rollback()  # ends the transaction
        except ERRORS:
            _quietly_close(conn)
            return
        if self._closed:
            _quietly_close(conn)
        else:
            self._idle.put((conn, time.monotonic()))


def _alive(conn: oracledb.Connection) -> bool:
    try:
        conn.ping()
        return True
    except ERRORS:
        return False


def _quietly_close(conn: oracledb.Connection) -> None:
    try:
        conn.close()
    except ERRORS:
        pass
