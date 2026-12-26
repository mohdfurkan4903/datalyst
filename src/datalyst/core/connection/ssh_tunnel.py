import base64
import hashlib

from pydantic import BaseModel, Field, field_validator, model_validator

from datalyst.core.connection.pem import read_pem

HOST_KEY_TYPES = ("ssh-", "ecdsa-")
HOST_KEY_LOOKS = (
    "The SSH host key must look like 'ssh-ed25519 AAAA...' (a line from known_hosts "
    "or the server's .pub file)."
)


class SshTunnel(BaseModel):
    host: str = Field(min_length=1, max_length=255)
    port: int = Field(default=22, ge=1, le=65535)
    user: str = Field(min_length=1, max_length=255)
    password: str | None = None
    private_key: str | None = None
    passphrase: str | None = None
    # The server's public key as "type base64" (as in known_hosts). Learned on
    # the first successful test when left empty, then required to match.
    host_key: str | None = None

    @field_validator("private_key")
    @classmethod
    def _read_private_key(cls, value: str | None) -> str | None:
        return read_pem(value, "SSH private key")

    @field_validator("host_key")
    @classmethod
    def _read_host_key(cls, value: str | None) -> str | None:
        """Takes "type key", and also a known_hosts line: "host type key"."""
        parts = (value or "").split()
        if not parts:
            return None
        if len(parts) >= 3 and not parts[0].startswith(HOST_KEY_TYPES):
            parts = parts[1:]
        if len(parts) < 2 or not _is_key(parts[0], parts[1]):
            raise ValueError(HOST_KEY_LOOKS)
        return f"{parts[0]} {parts[1]}"

    @model_validator(mode="after")
    def _check_that_it_can_sign_in(self) -> "SshTunnel":
        if not self.password and not self.private_key:
            raise ValueError("The SSH tunnel needs a password or a private key.")
        return self


def _is_key(key_type: str, encoded: str) -> bool:
    """A key starts with its type, after the length of that in four bytes."""
    try:
        key = base64.b64decode(encoded, validate=True)
    except ValueError:
        return False
    start = len(key_type).to_bytes(4) + key_type.encode()
    return key_type.startswith(HOST_KEY_TYPES) and key.startswith(start)


def host_key_fingerprint(host_key: str) -> str:
    """SHA256:... as ``ssh-keygen -lf`` prints it, for checking a key by eye."""
    raw = base64.b64decode(host_key.split()[1])
    digest = base64.b64encode(hashlib.sha256(raw).digest()).decode().rstrip("=")
    return f"SHA256:{digest}"
