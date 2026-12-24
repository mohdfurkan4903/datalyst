import ssl
from contextlib import AbstractContextManager
from functools import partial

import oracledb

from datalyst.connectors.answering import no_answer, within
from datalyst.connectors.connection import ConnectionSettings, TlsMode, TlsSettings
from datalyst.connectors.oracle.address import Address, encrypts
from datalyst.connectors.oracle.errors import ERRORS, explain_error
from datalyst.connectors.oracle.names import quote
from datalyst.connectors.oracle.pool import ConnectionPool, close_quietly
from datalyst.connectors.tls_context import build_context
from datalyst.connectors.tunnel import Tunnel
from datalyst.core.exceptions import ConfigurationError, QueryExecutionError

# Dates written as text compare correctly whatever the server's language is.
SESSION_SQL = (
    "ALTER SESSION SET NLS_DATE_FORMAT = 'YYYY-MM-DD HH24:MI:SS' "
    "NLS_TIMESTAMP_FORMAT = 'YYYY-MM-DD HH24:MI:SS.FF' "
    "NLS_NUMERIC_CHARACTERS = '.,'"
)


class OracleConnection:
    """Connects when it is first used, through an SSH tunnel if there is one."""

    def __init__(
        self,
        settings: ConnectionSettings,
        *,
        current_schema: str | None,
        timeout_seconds: float,
        pool_max_size: int,
        connect_timeout_seconds: float,
        learn_ssh_host_key: bool,
    ) -> None:
        self.address = Address.parse(settings.url)
        self.tls = _tls_context(settings.tls, self.address)
        self.tunnel = (
            Tunnel(
                settings.ssh,
                self.address.host,
                self.address.port,
                timeout_seconds=connect_timeout_seconds,
                learn_host_key=learn_ssh_host_key,
            )
            if settings.ssh
            else None
        )
        self.version: str | None = None  # known once connected
        self._current_schema = current_schema
        self._timeout_seconds = timeout_seconds
        self._connect_timeout = connect_timeout_seconds
        self._pool = ConnectionPool(
            self._connect, pool_max_size, connect_timeout_seconds
        )

    def lease(self) -> AbstractContextManager[oracledb.Connection]:
        """A connection in a read-only transaction."""
        return self._pool.lease()

    def check(self) -> None:
        if self.tunnel is not None:
            self.tunnel.check_remote()
        try:
            connection = self._connect()
        except ERRORS as e:
            raise QueryExecutionError(self.explain(e)) from e
        close_quietly(connection)

    def explain(self, error: BaseException) -> str:
        return explain_error(error, self.address, encrypted=self.tls is not None)

    def close(self) -> None:
        self._pool.close()
        if self.tunnel is not None:
            self.tunnel.close()

    def _connect(self) -> oracledb.Connection:
        connection = self._open()
        try:
            connection.call_timeout = int(self._timeout_seconds * 1000)
            self.version = connection.version
            with connection.cursor() as cursor:
                cursor.execute(SESSION_SQL)
                if self._current_schema is not None:
                    schema = quote(self._current_schema)
                    cursor.execute(f"ALTER SESSION SET CURRENT_SCHEMA = {schema}")
        except BaseException:
            close_quietly(connection)
            raise
        return connection

    def _open(self) -> oracledb.Connection:
        address = self.address
        host, port = address.host, address.port
        if self.tunnel is not None:
            host, port = "127.0.0.1", self.tunnel.start()
        has_capitals = address.user != address.user.lower()
        connect = partial(
            oracledb.connect,
            user=quote(address.user) if has_capitals else address.user,
            password=address.password or "",
            host=host,
            port=port,
            service_name=address.service,
            sid=address.sid,
            protocol="tcps" if self.tls else "tcp",
            ssl_context=self.tls,
            ssl_server_dn_match=False,  # done by the TLS context
            tcp_connect_timeout=self._connect_timeout,
            retry_count=0,
            program="Datalyst",
        )
        try:
            # The driver limits reaching the server, not waiting for its answer.
            return within(2 * self._connect_timeout, connect, close_quietly)
        except TimeoutError as e:
            raise oracledb.OperationalError(
                no_answer("Oracle", address.host, address.port)
            ) from e


def _tls_context(
    settings: TlsSettings | None, address: Address
) -> ssl.SSLContext | None:
    settings = settings or TlsSettings()
    mode = settings.mode or address.tls_mode
    if mode is None and (settings.ca_cert or settings.client_cert):
        mode = TlsMode.VERIFY_FULL
    if mode == TlsMode.PREFER:
        raise ConfigurationError(
            "Oracle can't choose whether to encrypt: its encrypted connections "
            "use another port (usually 2484). Choose disable, or require or a "
            "verify mode with that port."
        )
    if not encrypts(mode):
        return None
    return build_context(settings, mode, address.host)
