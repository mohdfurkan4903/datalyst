import contextlib
import logging
import socket
import threading

import paramiko

from datalyst.connectors.tunnel.channels import Address, DatabaseChannels
from datalyst.connectors.tunnel.failure_reasons import failure_reason
from datalyst.connectors.tunnel.forwarding import forward
from datalyst.connectors.tunnel.ssh_connection import SshConnection
from datalyst.core.connection import SshTunnel
from datalyst.core.exceptions import QueryExecutionError

logger = logging.getLogger(__name__)

LOOPBACK = "127.0.0.1"
MOST_WAITING_CONNECTIONS = 32


class Tunnel:
    """A local port that leads to the database, open from ``start`` to ``close``."""

    def __init__(
        self,
        settings: SshTunnel,
        remote_host: str,
        remote_port: int,
        *,
        timeout_seconds: float = 10,
        learn_host_key: bool = False,
    ) -> None:
        self._database = f"{remote_host}:{remote_port}"
        self._ssh = SshConnection(
            settings, timeout_seconds=timeout_seconds, learn_host_key=learn_host_key
        )
        self._channels = DatabaseChannels(
            (remote_host, remote_port), timeout_seconds=timeout_seconds
        )
        self._server: socket.socket | None = None
        self._lock = threading.Lock()  # for the SSH connection, the server and _closed
        self._closed = False

    @property
    def learned_host_key(self) -> str | None:
        return self._ssh.learned_host_key

    def start(self) -> int:
        """Connect to the SSH server and return the local port to use."""
        with self._lock:
            self._refuse_if_closed()
            self._ssh.transport()
            if self._server is None:
                self._server = _listen_on_free_port()
                threading.Thread(
                    target=self._accept_connections,
                    name=f"ssh-tunnel-{self._ssh.server}",
                    daemon=True,
                ).start()
            return self._server.getsockname()[1]

    def check_remote(self) -> None:
        """Make sure the SSH server can reach the database, for a clear message
        when it can't (the driver would only see a closed connection)."""
        channel = self._open_channel((LOOPBACK, 0))
        channel.close()

    def close(self) -> None:
        with self._lock:
            self._closed = True
            if self._server is not None:
                with contextlib.suppress(OSError):
                    self._server.close()
                self._server = None
            self._ssh.close()

    def _accept_connections(self) -> None:
        while True:
            server = self._server
            if server is None:
                return
            try:
                local, origin = server.accept()
            except OSError:
                return  # closed
            threading.Thread(
                target=self._serve_connection, args=(local, origin), daemon=True
            ).start()

    def _serve_connection(self, local: socket.socket, origin: Address) -> None:
        try:
            channel = self._open_channel(origin)
        except (QueryExecutionError, EOFError, paramiko.SSHException) as e:
            logger.warning("%s", e)
            local.close()
            return
        forward(local, channel)

    def _refuse_if_closed(self) -> None:
        if self._closed:
            raise QueryExecutionError("The SSH tunnel is closed.")

    def _open_channel(self, origin: Address) -> paramiko.Channel:
        with self._lock:
            self._refuse_if_closed()
            transport = self._ssh.transport()
        try:
            return self._channels.open(transport, origin)
        except (paramiko.SSHException, OSError, EOFError) as e:
            raise QueryExecutionError(
                f"The SSH server {self._ssh.server} could not reach the database at "
                f"{self._database}: {failure_reason(e)}"
            ) from e


def _listen_on_free_port() -> socket.socket:
    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    server.bind((LOOPBACK, 0))
    server.listen(MOST_WAITING_CONNECTIONS)
    return server
