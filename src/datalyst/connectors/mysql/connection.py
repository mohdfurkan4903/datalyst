import struct
from contextlib import AbstractContextManager

import pymysql
from pymysql.constants import CR

from datalyst.connectors.answering import no_answer
from datalyst.connectors.cloud_auth import TokenSource, token_source
from datalyst.connectors.connection import ConnectionSettings
from datalyst.connectors.mysql.address import Address
from datalyst.connectors.mysql.errors import explain_error
from datalyst.connectors.mysql.pool import ConnectionPool, Lease, close_quietly
from datalyst.connectors.mysql.row_limit import RowLimitConnection
from datalyst.connectors.mysql.tls import tls_arguments
from datalyst.connectors.mysql.versions import timeout_sql
from datalyst.connectors.pem_files import PemFiles
from datalyst.connectors.tunnel import Tunnel
from datalyst.core.exceptions import QueryExecutionError

READ_TIMEOUT_MARGIN_SECONDS = 10
# What PyMySQL fails with while it reads the greeting of another kind of server.
UNREADABLE_GREETING = (AssertionError, IndexError, ValueError, struct.error)


class MySQLConnection:
    """Connects when it is first used, through an SSH tunnel if there is one."""

    def __init__(
        self,
        settings: ConnectionSettings,
        *,
        timeout_seconds: float,
        pool_max_size: int,
        connect_timeout_seconds: float,
        learn_ssh_host_key: bool,
    ) -> None:
        address = Address.parse(settings.url)
        self.address = address
        self._files = PemFiles()
        self._tls = tls_arguments(settings, address, self._files)
        self.tunnel: Tunnel | None = None
        if settings.ssh:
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
                settings.cloud_auth, address.host, address.port, address.user or ""
            )
        self.server_version: str | None = None  # known once connected
        self._timeout_ms = int(timeout_seconds * 1000)
        self._connect_timeout = connect_timeout_seconds
        self._pool = ConnectionPool(
            self._connect, pool_max_size, connect_timeout_seconds
        )

    def lease(self) -> AbstractContextManager[Lease]:
        """A connection of a read-only session, without a transaction."""
        return self._pool.lease()

    def check(self) -> None:
        if self.tunnel is not None:
            self.tunnel.check_remote()
        # Not from the pool, which could hand out an older connection.
        try:
            connection = self._connect()
        except pymysql.MySQLError as e:
            raise QueryExecutionError(explain_error(e)) from e
        connection.close()

    def close(self) -> None:
        self._pool.close()
        if self.tunnel is not None:
            self.tunnel.close()
        self._files.close()

    def _connect(self) -> RowLimitConnection:
        connection = self._open()
        version = connection.get_server_info()
        try:
            with connection.cursor() as cursor:
                cursor.execute(timeout_sql(version, self._timeout_ms))
        except pymysql.MySQLError:
            # Never hand out a connection without its time limit.
            close_quietly(connection)
            raise
        self.server_version = version
        # The server stops a slow query itself; this is for one that vanished.
        connection._read_timeout = self._timeout_ms / 1000 + READ_TIMEOUT_MARGIN_SECONDS
        return connection

    def _open(self) -> RowLimitConnection:
        host, port = self.address.host, self.address.port
        if self.tunnel is not None:
            host, port = "127.0.0.1", self.tunnel.start()
        try:
            return self._sign_in(host, port)
        except pymysql.MySQLError as e:
            # It accepted the connection, then said nothing or hung up.
            if e.args and e.args[0] == CR.CR_SERVER_LOST:
                raise self._no_answer() from e
            raise
        except UNREADABLE_GREETING as e:
            raise self._no_answer() from e

    def _sign_in(self, host: str, port: int) -> RowLimitConnection:
        return RowLimitConnection(
            host=host,
            port=port,
            user=self.address.user,
            password=self._token() if self._token else self.address.password,
            database=self.address.database,
            **self._tls,
            charset="utf8mb4",
            autocommit=True,
            connect_timeout=max(1, int(self._connect_timeout)),
            read_timeout=max(1, self._connect_timeout),
            # Writes fail at the server, whatever the validator lets through.
            # This standard form works on MySQL and on every MariaDB version.
            init_command="SET SESSION TRANSACTION READ ONLY",
        )

    def _no_answer(self) -> pymysql.OperationalError:
        return pymysql.OperationalError(
            CR.CR_CONN_HOST_ERROR,
            no_answer("MySQL or MariaDB", self.address.host, self.address.port),
        )
