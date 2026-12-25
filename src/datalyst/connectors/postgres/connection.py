import threading
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import psycopg
from psycopg.conninfo import make_conninfo
from psycopg.rows import tuple_row
from psycopg_pool import ConnectionPool, PoolTimeout

from datalyst.connectors.cloud_auth import TokenSource, token_source
from datalyst.connectors.pem_files import PemFiles
from datalyst.connectors.postgres.address import Address
from datalyst.connectors.postgres.dates import keep_odd_dates
from datalyst.connectors.postgres.errors import explain_connection_error
from datalyst.connectors.postgres.tls import tls_parameters
from datalyst.connectors.tunnel import Tunnel
from datalyst.core.connection import ConnectionSettings
from datalyst.core.exceptions import (
    ConfigurationError,
    DatalystError,
    QueryExecutionError,
)

# The pool keeps trying in silence. After this long without a connection, the server
# is asked directly, which tells at once if it refuses.
SECONDS_UNTIL_ASKED = 2.0


class PostgresConnection:
    """Connects right away, through an SSH tunnel if there is one."""

    def __init__(
        self,
        settings: ConnectionSettings,
        *,
        timeout_seconds: float,
        pool_min_size: int,
        pool_max_size: int,
        connect_timeout_seconds: float,
        learn_ssh_host_key: bool,
    ) -> None:
        address = Address.parse(settings.url)
        self._files = PemFiles()
        self.parameters = {
            **address.parameters,
            **tls_parameters(settings, address, self._files),
        }
        self.tunnel: Tunnel | None = None
        if settings.ssh:
            if not address.names_one_host:
                raise ConfigurationError(
                    "An SSH tunnel needs one database host name in the address."
                )
            self.tunnel = Tunnel(
                settings.ssh,
                address.host,
                address.port,
                timeout_seconds=connect_timeout_seconds,
                learn_host_key=learn_ssh_host_key,
            )
        self._token: TokenSource | None = None
        if settings.cloud_auth:
            self._token = token_source(
                settings.cloud_auth, address.host, address.port, address.user
            )
        self._timeout_ms = int(timeout_seconds * 1000)
        self._connect_timeout = connect_timeout_seconds
        self._slots = threading.BoundedSemaphore(pool_max_size)
        self._pool = self._open_pool(pool_min_size, pool_max_size)

    def _open_pool(self, min_size: int, max_size: int) -> ConnectionPool:
        return ConnectionPool(
            self._current_address,
            min_size=min_size,
            max_size=max_size,
            timeout=self._connect_timeout,
            # Attempts are further and further apart. Starting over soon finds a server
            # that is back at once, and not only minutes later.
            reconnect_timeout=self._connect_timeout / 2,
            configure=_prepare_connection,
            # Connections die when the server restarts, and with the SSH session of
            # a tunnel: check each one before use, so that costs no failed query.
            check=ConnectionPool.check_connection,
            open=True,
        )

    @contextmanager
    def read_only_cursor(
        self, row_factory: Any = tuple_row
    ) -> Iterator[psycopg.Cursor]:
        """A cursor in a read-only transaction with the time limit."""
        with (
            self._slot(),
            self._pooled_connection() as connection,
            connection.transaction(),
            connection.cursor(row_factory=row_factory) as cursor,
        ):
            cursor.execute(
                "SELECT set_config('statement_timeout', %s, true)",
                (str(self._timeout_ms),),
            )
            yield cursor

    @contextmanager
    def _pooled_connection(self) -> Iterator[psycopg.Connection]:
        connection = self._take_connection()
        try:
            with connection:
                yield connection
        finally:
            self._pool.putconn(connection)

    def _take_connection(self) -> psycopg.Connection:
        if self._connect_timeout > SECONDS_UNTIL_ASKED:
            try:
                return self._pool.getconn(SECONDS_UNTIL_ASKED)
            except PoolTimeout:
                self._ask_server_directly()
        return self._pool.getconn()

    def _ask_server_directly(self) -> None:
        seconds_left = max(1, int(self._connect_timeout - SECONDS_UNTIL_ASKED))
        try:
            psycopg.connect(
                self._current_address(), connect_timeout=seconds_left
            ).close()
        except (psycopg.Error, DatalystError) as e:
            raise PoolTimeout(str(e)) from e

    @contextmanager
    def _slot(self) -> Iterator[None]:
        """Waits here for its turn, so that a pool that has no connection to give
        means that the server can't be reached."""
        if not self._slots.acquire(timeout=self._connect_timeout):
            raise psycopg.OperationalError(
                "All database connections are busy, try again."
            )
        try:
            yield
        finally:
            self._slots.release()

    def check(self) -> None:
        # A direct connection reports why it failed (wrong password, unknown
        # database); the pool only reports that it timed out.
        try:
            if self.tunnel is not None:
                self.tunnel.check_remote()
            with psycopg.connect(
                self._current_address(),
                connect_timeout=max(1, int(self._connect_timeout)),
            ) as connection:
                connection.read_only = True
                connection.execute("SELECT 1")
        except psycopg.Error as e:
            raise QueryExecutionError(explain_connection_error(e)) from e

    def close(self) -> None:
        self._pool.close()
        if self.tunnel is not None:
            self.tunnel.close()
        self._files.close()

    def _current_address(self) -> str:
        """With what can change between two connections: the tunnel's port and the
        token."""
        parameters = dict(self.parameters)
        if self.tunnel is not None:
            # Connect to the tunnel; TLS still checks the real host name.
            parameters["hostaddr"] = "127.0.0.1"
            parameters["port"] = str(self.tunnel.start())
        if self._token is not None:
            parameters["password"] = self._token()
        return make_conninfo(**parameters)


def _prepare_connection(connection: psycopg.Connection) -> None:
    connection.read_only = True
    keep_odd_dates(connection)
