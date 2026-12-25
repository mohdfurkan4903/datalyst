import base64
import io
import re
import struct

import paramiko

from datalyst.core.exceptions import QueryExecutionError

KEY_TYPES = (paramiko.Ed25519Key, paramiko.ECDSAKey, paramiko.RSAKey)
# OpenSSH keys report a wrong passphrase as mismatched check ints.
WRONG_PASSPHRASE_WORDS = ("passphrase", "decrypt", "checkints")
OPENSSH_KEY = re.compile(
    "-----BEGIN OPENSSH PRIVATE KEY-----(.*?)-----END OPENSSH PRIVATE KEY-----",
    re.DOTALL,
)
OPENSSH_MAGIC = b"openssh-key-v1\0"
# How often the passphrase is scrambled: ``ssh-keygen -a``, normally 16 to 100. The key
# says so itself, and 1000 rounds already take several seconds.
MOST_ROUNDS = 1000


def load_private_key(pem: str, passphrase: str | None) -> paramiko.PKey:
    if _passphrase_rounds(pem) > MOST_ROUNDS:
        raise QueryExecutionError(
            f"The SSH private key uses more than {MOST_ROUNDS} rounds for its "
            "passphrase, which takes too long to read. Save it with fewer: "
            "ssh-keygen -p -a 100 -f <key file>."
        )
    problem = "it is damaged, or not an RSA, ECDSA or Ed25519 private key"
    for key_type in KEY_TYPES:
        try:
            return _read_key(key_type, pem, passphrase)
        except paramiko.PasswordRequiredException as e:
            raise QueryExecutionError(
                "The SSH private key is protected by a passphrase; enter it."
            ) from e
        except paramiko.SSHException as e:
            if _is_wrong_passphrase(e):
                problem = "the passphrase is wrong"
    raise QueryExecutionError(f"Could not read the SSH private key: {problem}.")


def _read_key(
    key_type: type[paramiko.PKey], pem: str, passphrase: str | None
) -> paramiko.PKey:
    try:
        return key_type.from_private_key(io.StringIO(pem), password=passphrase or None)
    except paramiko.SSHException:
        raise
    except Exception as e:  # several libraries parse the key, each with its own errors
        raise paramiko.SSHException("damaged, or a key of another type") from e


def _passphrase_rounds(pem: str) -> int:
    """0 for a key without a passphrase, and for one that can't be read."""
    found = OPENSSH_KEY.search(pem)
    if found is None:
        return 0
    try:
        content = base64.b64decode(found[1]).removeprefix(OPENSSH_MAGIC)
        _cipher, content = _first_text(content)
        method, content = _first_text(content)
        options, _ = _first_text(content)
        if method != b"bcrypt":
            return 0
        _salt, rounds = _first_text(options)
        return struct.unpack(">I", rounds)[0]
    except (ValueError, struct.error):
        return 0


def _first_text(content: bytes) -> tuple[bytes, bytes]:
    """The text at the start, which has its length before it, and what follows."""
    [length] = struct.unpack_from(">I", content)
    end = 4 + length
    return content[4:end], content[end:]


def _is_wrong_passphrase(error: paramiko.SSHException) -> bool:
    message = str(error).lower()
    return any(word in message for word in WRONG_PASSPHRASE_WORDS)
