"""SSH tunnels: reach a database that only a bastion (jump) host can see.

The tunnel listens on a free local port (127.0.0.1 only) and carries every
connection made to it through the SSH server to the database. The driver
connects to that local port; TLS, when on, still checks the database's real
host name, end to end.

The SSH server is checked against its saved host key, as ``ssh`` does with
``known_hosts``. When no key is saved yet, a connection test learns it (trust
on first use) and it is saved with the source; after that a different key is
refused, since it could mean someone is intercepting the connection.
"""

import base64
import contextlib
import io
import logging
import select
import socket
import threading

import paramiko

from datalyst.connectors.connection import SshTunnel, host_key_fingerprint
from datalyst.core.exceptions import QueryExecutionError

logger = logging.getLogger(__name__)

KEEPALIVE_SECONDS = 30
REASON_ATTEMPTS = 3
REASON_LOST = "Unable to open channel."  # Paramiko's words for no reason at all
BUFFER_BYTES = 64 * 1024
KEY_TYPES = (paramiko.Ed25519Key, paramiko.ECDSAKey, paramiko.RSAKey)


class _Learn(paramiko.MissingHostKeyPolicy):
    """Accept an unknown server once, remembering its key."""

    def __init__(self) -> None:
        self.key: paramiko.PKey | None = None

    def missing_host_key(self, client, hostname, key) -> None:
        self.key = key


def host_key_text(key: paramiko.PKey) -> str:
    return f"{key.get_name()} {key.get_base64()}"


def load_private_key(pem: str, passphrase: str | None) -> paramiko.PKey:
    problem = "it is not an RSA, ECDSA or Ed25519 private key"
    for kind in KEY_TYPES:
        try:
            return kind.from_private_key(io.StringIO(pem), password=passphrase or None)
        except paramiko.PasswordRequiredException as e:
            raise QueryExecutionError(
                "The SSH private key is protected by a passphrase; enter it."
            ) from e
        except paramiko.SSHException as e:
            # OpenSSH keys report a wrong passphrase as mismatched check ints.
            if any(w in str(e).lower() for w in ("passphrase", "decrypt", "checkints")):
                problem = "the passphrase is wrong"
            continue
        except ValueError:
            continue
    raise QueryExecutionError(f"Could not read the SSH private key: {problem}.")


class Tunnel:
    def __init__(
        self,
        settings: SshTunnel,
        remote_host: str,
        remote_port: int,
        *,
        timeout_seconds: float = 10,
        learn_host_key: bool = False,
    ) -> None:
        self._settings = settings
        self._remote = (remote_host, remote_port)
        self._timeout = timeout_seconds
        self._learn = learn_host_key
        self._client: paramiko.SSHClient | None = None
        self._server: socket.socket | None = None
        self._lock = threading.Lock()
        self._closed = False
        self._refusal: paramiko.ChannelException | None = None
        self.learned_host_key: str | None = None

    @property
    def where(self) -> str:
        return f"{self._settings.host}:{self._settings.port}"

    def start(self) -> int:
        """Connect to the SSH server and return the local port to use."""
        with self._lock:
            self._connect()
            if self._server is None:
                server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                server.bind(("127.0.0.1", 0))
                server.listen(32)
                self._server = server
                threading.Thread(
                    target=self._accept, name=f"ssh-tunnel-{self.where}", daemon=True
                ).start()
            return self._server.getsockname()[1]

    def check_remote(self) -> None:
        """Make sure the SSH server can reach the database, for a clear message
        when it can't (the driver would only see a closed connection)."""
        channel = self._open_channel(("127.0.0.1", 0))
        channel.close()

    def close(self) -> None:
        with self._lock:
            self._closed = True
            if self._server is not None:
                try:
                    self._server.close()
                except OSError:
                    pass
                self._server = None
            if self._client is not None:
                self._client.close()
                self._client = None

    # Connecting --------------------------------------------------------------

    def _connect(self) -> paramiko.Transport:
        transport = self._client.get_transport() if self._client else None
        if transport is not None and transport.is_active():
            return transport
        if self._client is not None:
            self._client.close()
        settings = self._settings
        client = paramiko.SSHClient()
        learner = None
        if settings.host_key:
            kind, data = settings.host_key.split()
            key = paramiko.PKey.from_type_string(kind, base64.b64decode(data))
            name = (
                settings.host
                if settings.port == 22
                else f"[{settings.host}]:{settings.port}"
            )
            client.get_host_keys().add(name, kind, key)
            client.set_missing_host_key_policy(paramiko.RejectPolicy())
        elif self._learn:
            learner = _Learn()
            client.set_missing_host_key_policy(learner)
        else:
            raise QueryExecutionError(
                f"The SSH server {self.where} has no saved host key. Test the "
                "connection in Datalyst to check and save it."
            )
        key = (
            load_private_key(settings.private_key, settings.passphrase)
            if settings.private_key
            else None
        )
        try:
            client.connect(
                settings.host,
                port=settings.port,
                username=settings.user,
                password=settings.password or None,
                pkey=key,
                timeout=self._timeout,
                banner_timeout=self._timeout,
                auth_timeout=self._timeout,
                # Only the credentials given here: never this server's own keys.
                allow_agent=False,
                look_for_keys=False,
            )
        except paramiko.BadHostKeyException as e:
            client.close()
            raise QueryExecutionError(
                f"The SSH server {self.where} sent a different host key "
                f"({host_key_fingerprint(host_key_text(e.key))}) from the saved one "
                f"({host_key_fingerprint(settings.host_key or '')}). Someone may be "
                "intercepting the connection. If the server was rebuilt, clear the "
                "saved key and test the connection again."
            ) from e
        except paramiko.AuthenticationException as e:
            client.close()
            raise QueryExecutionError(
                f"SSH sign-in to {self.where} as {settings.user} failed: check the "
                "user name, password or private key."
            ) from e
        except (paramiko.SSHException, OSError) as e:
            client.close()
            raise QueryExecutionError(
                f"Could not reach the SSH server {self.where}: {_reason(e)}"
            ) from e
        if learner is not None and learner.key is not None:
            self.learned_host_key = host_key_text(learner.key)
        transport = client.get_transport()
        transport.set_keepalive(KEEPALIVE_SECONDS)
        self._client = client
        return transport

    def _open_channel(self, origin: tuple[str, int]) -> paramiko.Channel:
        with self._lock:
            if self._closed:
                raise QueryExecutionError("The SSH tunnel is closed.")
            transport = self._connect()
        try:
            return self._channel(transport, origin)
        except (paramiko.ChannelException, paramiko.SSHException, OSError) as e:
            host, port = self._remote
            raise QueryExecutionError(
                f"The SSH server {self.where} could not reach the database at "
                f"{host}:{port}: {_reason(e)}"
            ) from e

    def _channel(
        self, transport: paramiko.Transport, origin: tuple[str, int]
    ) -> paramiko.Channel:
        """Paramiko keeps one error for all channels: when several are refused at
        once, only one learns the reason. The others ask again, and in the end take
        the reason the server last gave for this same database."""
        for _attempt in range(REASON_ATTEMPTS):
            try:
                channel = transport.open_channel(
                    "direct-tcpip", self._remote, origin, timeout=self._timeout
                )
            except paramiko.ChannelException as e:
                self._refusal = e
                raise
            except paramiko.SSHException as e:
                if str(e) != REASON_LOST or not transport.is_active():
                    raise
                lost = e
            else:
                self._refusal = None
                return channel
        raise self._refusal or lost

    # Forwarding --------------------------------------------------------------

    def _accept(self) -> None:
        while True:
            server = self._server
            if server is None:
                return
            try:
                local, origin = server.accept()
            except OSError:
                return  # closed
            threading.Thread(
                target=self._forward, args=(local, origin), daemon=True
            ).start()

    def _forward(self, local: socket.socket, origin: tuple[str, int]) -> None:
        try:
            channel = self._open_channel(origin)
        except (QueryExecutionError, EOFError, paramiko.SSHException) as e:
            logger.warning("%s", e)
            local.close()
            return
        try:
            while True:
                readable, _, _ = select.select([local, channel], [], [], 60)
                if local in readable:
                    data = local.recv(BUFFER_BYTES)
                    if not data:
                        break
                    channel.sendall(data)
                if channel in readable:
                    data = channel.recv(BUFFER_BYTES)
                    if not data:
                        break
                    local.sendall(data)
                if channel.closed:
                    break
        except (OSError, EOFError, ValueError, paramiko.SSHException):
            # Either side went away (ValueError: select on a just-closed socket);
            # the driver sees a closed connection and reports it.
            pass
        finally:
            with contextlib.suppress(Exception):
                channel.close()  # may fail once the SSH session is gone
            local.close()


def _reason(error: BaseException) -> str:
    if isinstance(error, paramiko.ChannelException):
        return {
            1: "the server does not allow forwarding (AllowTcpForwarding)",
            2: "connection failed",
            3: "unknown channel type",
            4: "resource shortage",
        }.get(error.code, str(error))
    if isinstance(error, socket.timeout | TimeoutError):
        return "timed out"
    text = " ".join(str(error).split())
    return text or type(error).__name__
