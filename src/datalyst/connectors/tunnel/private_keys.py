import io

import paramiko

from datalyst.core.exceptions import QueryExecutionError

KEY_TYPES = (paramiko.Ed25519Key, paramiko.ECDSAKey, paramiko.RSAKey)
# OpenSSH keys report a wrong passphrase as mismatched check ints.
WRONG_PASSPHRASE_WORDS = ("passphrase", "decrypt", "checkints")


def load_private_key(pem: str, passphrase: str | None) -> paramiko.PKey:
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


def _is_wrong_passphrase(error: paramiko.SSHException) -> bool:
    message = str(error).lower()
    return any(word in message for word in WRONG_PASSPHRASE_WORDS)
