from datalyst.connectors.connection import (
    VERIFYING,
    ConnectionSettings,
    TlsMode,
    TlsSettings,
)
from datalyst.connectors.sqlserver.address import ServerAddress
from datalyst.connectors.sqlserver.tls import (
    encrypting_context,
    register_context,
    verifying_context,
)
from datalyst.core.exceptions import ConfigurationError


def register_tls(connection: ConnectionSettings, address: ServerAddress) -> str | None:
    """The registered TLS context's key, or None for no TLS.

    Without a mode, connections are encrypted without checking the
    certificate: SQL Server always offers TLS (with a certificate it made
    itself when none was installed), and the alternative sends the login
    in the clear. Client certificates don't apply: SQL Server doesn't
    accept them as a sign-in.
    """
    settings = connection.tls or TlsSettings()
    if settings.client_cert or settings.client_key:
        raise ConfigurationError(
            "SQL Server does not sign in with client certificates: remove them "
            "and use a login, or Microsoft Entra ID on Azure SQL."
        )
    mode = settings.mode or address.tls_mode
    if mode == TlsMode.DISABLE:
        if connection.cloud_auth:
            raise ConfigurationError(
                "Cloud sign-in needs TLS: choose a mode other than disable."
            )
        return None
    if mode not in VERIFYING:
        return register_context(encrypting_context())
    server_name = address.certificate_host or address.host
    return register_context(
        verifying_context(
            ca_pem=settings.ca_cert,
            server_name=server_name if mode == TlsMode.VERIFY_FULL else None,
        )
    )
