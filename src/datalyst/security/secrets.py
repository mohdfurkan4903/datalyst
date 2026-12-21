"""Encryption of stored secrets: database passwords, keys and certificates.

Set ``DATALYST_SECRET_KEY`` (any long random string) on every API and worker
process and secrets are encrypted before they reach the metastore. To rotate
it, set the new key and list the old one in ``DATALYST_PREVIOUS_SECRET_KEYS``
(comma-separated), then run ``datalyst migrate`` to re-encrypt everything.

Without a key Datalyst still works, storing secrets as plain text, and warns.
Values written before a key was set are read as they are and encrypted by the
next ``datalyst migrate``.
"""

import base64
import hashlib
import os
from dataclasses import dataclass

from cryptography.fernet import Fernet, InvalidToken, MultiFernet

from datalyst.core.exceptions import ConfigurationError

PREFIX = "enc:v1:"
KEY_VARIABLE = "DATALYST_SECRET_KEY"
PREVIOUS_KEYS_VARIABLE = "DATALYST_PREVIOUS_SECRET_KEYS"
MIN_KEY_LENGTH = 16


def _fernet(key: str) -> Fernet:
    # Any string works as a key; Fernet needs 32 bytes, so derive them.
    digest = hashlib.sha256(f"datalyst-secrets:{key}".encode()).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


@dataclass(frozen=True)
class SecretBox:
    """Encrypts with the current key; decrypts with the current or an old one."""

    keys: tuple[str, ...] = ()

    @classmethod
    def from_env(cls) -> "SecretBox":
        current = os.getenv(KEY_VARIABLE, "").strip()
        previous = [
            key.strip()
            for key in os.getenv(PREVIOUS_KEYS_VARIABLE, "").split(",")
            if key.strip()
        ]
        if not current:
            if previous:
                raise ConfigurationError(
                    f"{PREVIOUS_KEYS_VARIABLE} is set but {KEY_VARIABLE} is not."
                )
            return cls()
        if len(current) < MIN_KEY_LENGTH:
            raise ConfigurationError(
                f"{KEY_VARIABLE} is too short: use at least {MIN_KEY_LENGTH} "
                "random characters, for example from `openssl rand -base64 32`."
            )
        return cls((current, *previous))

    @property
    def enabled(self) -> bool:
        return bool(self.keys)

    def encrypt(self, value: str) -> str:
        if not self.enabled or is_encrypted(value):
            return value
        return PREFIX + _fernet(self.keys[0]).encrypt(value.encode()).decode()

    def decrypt(self, value: str) -> str:
        if not is_encrypted(value):
            return value
        if not self.enabled:
            raise ConfigurationError(
                f"Stored secrets are encrypted: set {KEY_VARIABLE} to the key "
                "used to encrypt them."
            )
        token = value[len(PREFIX) :].encode()
        try:
            return MultiFernet([_fernet(k) for k in self.keys]).decrypt(token).decode()
        except InvalidToken as e:
            raise ConfigurationError(
                f"Could not decrypt a stored secret: {KEY_VARIABLE} is not the key "
                f"it was encrypted with. If you changed the key, list the old one in "
                f"{PREVIOUS_KEYS_VARIABLE}."
            ) from e

    def needs_rewrite(self, value: str) -> bool:
        """Plain text, or encrypted with an old key."""
        if not self.enabled:
            return False
        if not is_encrypted(value):
            return True
        token = value[len(PREFIX) :].encode()
        try:
            _fernet(self.keys[0]).decrypt(token)
        except InvalidToken:
            return True
        return False

    def rewrite(self, value: str) -> str:
        return self.encrypt(self.decrypt(value))


def is_encrypted(value: str) -> bool:
    return value.startswith(PREFIX)
