import base64

import paramiko

from datalyst.core.connection import SshTunnel

SSH_PORT = 22


class HostKeyLearner(paramiko.MissingHostKeyPolicy):
    """Accepts an unknown server, and remembers its key."""

    def __init__(self) -> None:
        self.key: paramiko.PKey | None = None

    def missing_host_key(self, client, hostname, key) -> None:
        self.key = key


def accept_only_saved_key(client: paramiko.SSHClient, settings: SshTunnel) -> None:
    key_type, encoded_key = settings.host_key.split()
    key = paramiko.PKey.from_type_string(key_type, base64.b64decode(encoded_key))
    client.get_host_keys().add(_name_in_known_hosts(settings), key_type, key)
    client.set_missing_host_key_policy(paramiko.RejectPolicy())


def host_key_text(key: paramiko.PKey) -> str:
    return f"{key.get_name()} {key.get_base64()}"


def _name_in_known_hosts(settings: SshTunnel) -> str:
    if settings.port == SSH_PORT:
        return settings.host
    return f"[{settings.host}]:{settings.port}"
