"""A small SSH server for tunnel tests, speaking the real SSH protocol.

It signs users in by password or public key and forwards ``direct-tcpip``
channels (what ``ssh -L`` and Datalyst's tunnel use) to the requested host.
"""

import contextlib
import select
import socket
import threading

import paramiko


class _Interface(paramiko.ServerInterface):
    def __init__(self, server: "SshServer") -> None:
        self.server = server
        self.destinations: dict[int, socket.socket] = {}

    def get_allowed_auths(self, username: str) -> str:
        return "password,publickey"

    def check_auth_password(self, username: str, password: str) -> int:
        ok = username == self.server.user and password == self.server.password
        return paramiko.AUTH_SUCCESSFUL if ok else paramiko.AUTH_FAILED

    def check_auth_publickey(self, username: str, key: paramiko.PKey) -> int:
        allowed = self.server.client_key
        ok = (
            username == self.server.user
            and allowed is not None
            and key.get_base64() == allowed.get_base64()
        )
        return paramiko.AUTH_SUCCESSFUL if ok else paramiko.AUTH_FAILED

    def check_channel_request(self, kind: str, chanid: int) -> int:
        return paramiko.OPEN_FAILED_ADMINISTRATIVELY_PROHIBITED

    def check_channel_direct_tcpip_request(self, chanid, origin, destination) -> int:
        if not self.server.allow_forwarding:
            return paramiko.OPEN_FAILED_ADMINISTRATIVELY_PROHIBITED
        # Like OpenSSH: connect first, and refuse the channel if that fails.
        try:
            self.destinations[chanid] = socket.create_connection(destination, timeout=5)
        except OSError:
            return paramiko.OPEN_FAILED_CONNECT_FAILED
        return paramiko.OPEN_SUCCEEDED


class SshServer:
    def __init__(
        self,
        user: str = "tunnel",
        password: str | None = "tunnel-pass",
        client_key: paramiko.PKey | None = None,
        host_key: paramiko.PKey | None = None,
    ) -> None:
        self.user = user
        self.password = password
        self.client_key = client_key
        self.host_key = host_key or paramiko.Ed25519Key.from_private_key(
            _generated_ed25519()
        )
        self.allow_forwarding = True
        self.channels_opened = 0
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._sock.bind(("127.0.0.1", 0))
        self._sock.listen(16)
        self.port = self._sock.getsockname()[1]
        self._transports: list[paramiko.Transport] = []
        self._stopped = False
        threading.Thread(target=self._serve, daemon=True).start()

    @property
    def host_key_line(self) -> str:
        return f"{self.host_key.get_name()} {self.host_key.get_base64()}"

    def close(self) -> None:
        self._stopped = True
        with contextlib.suppress(OSError):
            self._sock.close()
        for transport in self._transports:
            transport.close()

    def drop_connections(self) -> None:
        """Cut every SSH connection, as a restarted bastion would."""
        for transport in self._transports:
            transport.close()
        self._transports.clear()

    def _serve(self) -> None:
        while not self._stopped:
            try:
                client, _ = self._sock.accept()
            except OSError:
                return
            threading.Thread(target=self._session, args=(client,), daemon=True).start()

    def _session(self, client: socket.socket) -> None:
        transport = paramiko.Transport(client)
        transport.add_server_key(self.host_key)
        interface = _Interface(self)
        try:
            transport.start_server(server=interface)
        except (paramiko.SSHException, EOFError, OSError):
            return
        self._transports.append(transport)
        while transport.is_active():
            channel = transport.accept(timeout=1)
            if channel is None:
                continue
            destination = interface.destinations.pop(channel.get_id(), None)
            if destination is None:
                channel.close()
                continue
            self.channels_opened += 1
            threading.Thread(
                target=_pump, args=(channel, destination), daemon=True
            ).start()


def _pump(channel: paramiko.Channel, remote: socket.socket) -> None:
    remote.settimeout(None)
    try:
        while True:
            readable, _, _ = select.select([channel, remote], [], [], 30)
            if channel in readable:
                data = channel.recv(65536)
                if not data:
                    break
                remote.sendall(data)
            if remote in readable:
                data = remote.recv(65536)
                if not data:
                    break
                channel.sendall(data)
    except OSError:
        pass
    finally:
        with contextlib.suppress(Exception):
            channel.close()
        remote.close()


def _generated_ed25519():
    import io

    return io.StringIO(generate_openssh_key())


def generate_openssh_key(passphrase: str | None = None) -> str:
    """A new Ed25519 private key in OpenSSH format, as ``ssh-keygen`` writes."""
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ed25519

    encryption = (
        serialization.BestAvailableEncryption(passphrase.encode())
        if passphrase
        else serialization.NoEncryption()
    )
    return (
        ed25519.Ed25519PrivateKey.generate()
        .private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.OpenSSH, encryption
        )
        .decode()
    )
