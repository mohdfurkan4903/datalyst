import paramiko

from datalyst.connectors.tunnel.failure_reasons import failure_reason
from datalyst.connectors.tunnel.host_keys import (
    HostKeyLearner,
    accept_only_saved_key,
    host_key_text,
)
from datalyst.connectors.tunnel.private_keys import load_private_key
from datalyst.core.connection import SshTunnel, host_key_fingerprint
from datalyst.core.exceptions import QueryExecutionError

KEEPALIVE_SECONDS = 30


class SshConnection:
    """Signs in to the SSH server when it is first needed, and again after the
    connection was lost. Not safe to use from several threads at once."""

    def __init__(
        self, settings: SshTunnel, *, timeout_seconds: float, learn_host_key: bool
    ) -> None:
        self._settings = settings
        self._timeout = timeout_seconds
        self._learn_host_key = learn_host_key
        self._client: paramiko.SSHClient | None = None
        self.learned_host_key: str | None = None

    @property
    def server(self) -> str:
        return f"{self._settings.host}:{self._settings.port}"

    def transport(self) -> paramiko.Transport:
        """What channels are opened on."""
        if self._client is not None:
            transport = self._client.get_transport()
            if transport is not None and transport.is_active():
                return transport
            self._client.close()
        self._client = self._connect()
        return self._client.get_transport()

    def close(self) -> None:
        if self._client is not None:
            self._client.close()
            self._client = None

    def _connect(self) -> paramiko.SSHClient:
        client = paramiko.SSHClient()
        learner = HostKeyLearner()
        if self._settings.host_key:
            accept_only_saved_key(client, self._settings)
        elif self._learn_host_key:
            client.set_missing_host_key_policy(learner)
        else:
            raise QueryExecutionError(
                f"The SSH server {self.server} has no saved host key. Test the "
                "connection in Datalyst to check and save it."
            )
        self._sign_in(client)
        if learner.key is not None:
            self.learned_host_key = host_key_text(learner.key)
        client.get_transport().set_keepalive(KEEPALIVE_SECONDS)
        return client

    def _sign_in(self, client: paramiko.SSHClient) -> None:
        settings = self._settings
        private_key = None
        if settings.private_key:
            private_key = load_private_key(settings.private_key, settings.passphrase)
        try:
            client.connect(
                settings.host,
                port=settings.port,
                username=settings.user,
                password=settings.password or None,
                pkey=private_key,
                timeout=self._timeout,
                banner_timeout=self._timeout,
                auth_timeout=self._timeout,
                # Only the credentials given here: never this server's own keys.
                allow_agent=False,
                look_for_keys=False,
            )
        except (paramiko.SSHException, OSError) as e:
            client.close()
            raise QueryExecutionError(self._explain_failed_sign_in(e)) from e

    def _explain_failed_sign_in(self, error: paramiko.SSHException | OSError) -> str:
        if isinstance(error, paramiko.BadHostKeyException):
            sent_key = host_key_fingerprint(host_key_text(error.key))
            saved_key = host_key_fingerprint(self._settings.host_key or "")
            return (
                f"The SSH server {self.server} sent a different host key "
                f"({sent_key}) from the saved one ({saved_key}). Someone may be "
                "intercepting the connection. If the server was rebuilt, clear the "
                "saved key and test the connection again."
            )
        if isinstance(error, paramiko.AuthenticationException):
            return (
                f"SSH sign-in to {self.server} as {self._settings.user} failed: check "
                "the user name, password or private key."
            )
        return f"Could not reach the SSH server {self.server}: {failure_reason(error)}"
