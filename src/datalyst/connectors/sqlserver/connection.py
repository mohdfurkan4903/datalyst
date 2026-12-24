import contextlib
import logging
import socket

import pytds
from pytds.instance_browser_client import resolve_instance_port

from datalyst.connectors.answering import no_answer
from datalyst.connectors.cloud_auth import TokenSource, sql_server_token_source
from datalyst.connectors.connection import ConnectionSettings
from datalyst.connectors.sqlserver.address import ServerAddress, parse_address
from datalyst.connectors.sqlserver.errors import ERRORS, explain_error
from datalyst.connectors.sqlserver.long_values import MOST_BYTES, cut_long_values
from datalyst.connectors.sqlserver.pool import close_quietly
from datalyst.connectors.sqlserver.tls import clear_tls_problem, unregister_context
from datalyst.connectors.sqlserver.tls_settings import register_tls
from datalyst.connectors.sqlserver.version import ServerVersion
from datalyst.connectors.tunnel import Tunnel
from datalyst.core.exceptions import ConfigurationError, QueryExecutionError

# python-tds logs every query and packet at INFO: keep its warnings only.
logging.getLogger("pytds").setLevel(logging.WARNING)
cut_long_values()


class ConnectionOpener:
    """Opens connections to one server, through an SSH tunnel if there is one."""

    def __init__(
        self,
        settings: ConnectionSettings,
        *,
        query_timeout_seconds: float,
        connect_timeout_seconds: float,
        learn_ssh_host_key: bool,
    ) -> None:
        self.address = parse_address(settings.url)
        if settings.ssh and self.address.port is None:
            raise ConfigurationError(
                "Through an SSH tunnel, give the instance's port: the SQL Server "
                "Browser that finds it can't be reached through the tunnel."
            )
        self._token: TokenSource | None = (
            sql_server_token_source(settings.cloud_auth)
            if settings.cloud_auth
            else None
        )
        self.tls_key = register_tls(settings, self.address)
        self.tunnel = _make_tunnel(
            settings, self.address, connect_timeout_seconds, learn_ssh_host_key
        )
        self._query_timeout = query_timeout_seconds
        self._connect_timeout = connect_timeout_seconds
        self.server_version: ServerVersion | None = None  # known once connected

    def check(self) -> None:
        if self.tunnel is not None:
            self.tunnel.check_remote()
        try:
            connection = self.open()
        except ERRORS as e:
            raise QueryExecutionError(self.explain(e)) from e
        close_quietly(connection)

    def open(self) -> pytds.Connection:
        port = self.address.port
        if port is None:
            port = _find_instance_port(
                self.address.host, self.address.instance, self._connect_timeout
            )
        connection = self._sign_in(self._open_socket(port), port)
        try:
            self._prepare(connection)
        except BaseException:
            close_quietly(connection)
            raise
        return connection

    def explain(self, error: BaseException) -> str:
        return explain_error(
            error, self.address.host, uses_tls=self.tls_key is not None
        )

    def close(self) -> None:
        if self.tunnel is not None:
            self.tunnel.close()
        if self.tls_key:
            unregister_context(self.tls_key)

    def _open_socket(self, port: int) -> socket.socket:
        host = self.address.host
        if self.tunnel is not None:
            host, port = "127.0.0.1", self.tunnel.start()
        return socket.create_connection((host, port), self._connect_timeout)

    def _sign_in(self, sock: socket.socket, port: int) -> pytds.Connection:
        clear_tls_problem()
        address = self.address
        try:
            return pytds.connect(
                # The real host, also through a tunnel: Azure SQL routes by it
                # and the certificate is checked against it.
                dsn=address.host,
                port=port,
                database=address.database,
                user=None if self._token else address.user,
                password=None if self._token else address.password,
                access_token_callable=self._token,
                cafile=self.tls_key,
                validate_host=False,  # done by tls.py, in the handshake
                sock=sock,
                disable_connect_retry=True,
                login_timeout=self._connect_timeout,
                timeout=self._query_timeout,
                autocommit=False,
                appname="Datalyst",
            )
        except (ValueError, TimeoutError) as e:
            # ValueError: the driver can't read what it was sent.
            _close_socket(sock)
            where = address.port or address.instance
            raise pytds.OperationalError(
                no_answer("SQL Server", address.host, where)
            ) from e
        except BaseException:
            _close_socket(sock)
            raise

    def _prepare(self, connection: pytds.Connection) -> None:
        with connection.cursor() as cursor:
            # Never wait on a lock longer than a query may run, and lose
            # any deadlock rather than the application's own work.
            cursor.execute(
                f"SET LOCK_TIMEOUT {int(self._query_timeout * 1000)}; "
                "SET DEADLOCK_PRIORITY LOW; "
                # The server cuts long values (but not XML: see long_values.py).
                f"SET TEXTSIZE {MOST_BYTES}; "
                "SELECT CAST(SERVERPROPERTY('ProductMajorVersion') AS int), "
                "CAST(SERVERPROPERTY('EngineEdition') AS int)"
            )
            major, edition = cursor.fetchone()
        connection.rollback()
        self.server_version = ServerVersion(int(major or 0), int(edition or 0))


def _make_tunnel(
    settings: ConnectionSettings,
    address: ServerAddress,
    timeout_seconds: float,
    learn_host_key: bool,
) -> Tunnel | None:
    if not settings.ssh:
        return None
    return Tunnel(
        settings.ssh,
        address.host,
        address.port,
        timeout_seconds=timeout_seconds,
        learn_host_key=learn_host_key,
    )


def _find_instance_port(host: str, instance: str | None, timeout: float) -> int:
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


def _close_socket(sock: socket.socket) -> None:
    with contextlib.suppress(OSError):
        sock.close()
