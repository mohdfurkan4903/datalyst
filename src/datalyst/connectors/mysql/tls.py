import ssl
from typing import Any

from datalyst.connectors.mysql.address import Address
from datalyst.connectors.pem_files import PemFiles
from datalyst.core.connection import VERIFYING, ConnectionSettings, TlsMode, TlsSettings
from datalyst.core.exceptions import ConfigurationError


class _ServerNameContext(ssl.SSLContext):
    """Checks the certificate against the database's real host name even when
    connecting through an SSH tunnel on 127.0.0.1."""

    server_name: str

    def wrap_socket(self, sock, *args, **options):
        options["server_hostname"] = self.server_name
        return super().wrap_socket(sock, *args, **options)


def tls_arguments(
    settings: ConnectionSettings, address: Address, files: PemFiles
) -> dict[str, Any]:
    """PyMySQL's TLS arguments. Without a context it uses TLS when the server
    offers it (prefer); with one, TLS is required and the connection fails
    on a server without it."""
    tls = settings.tls or TlsSettings()
    mode = tls.mode or address.tls_mode or TlsMode.PREFER
    if settings.cloud_auth and mode == TlsMode.PREFER:
        mode = TlsMode.REQUIRE  # tokens are sent in clear text: encrypt
    if mode == TlsMode.DISABLE:
        return {"ssl_disabled": True}
    if mode == TlsMode.PREFER and not tls.client_cert:
        return {}
    return {"ssl": _tls_context(tls, mode, address, files)}


def _tls_context(
    tls: TlsSettings, mode: TlsMode, address: Address, files: PemFiles
) -> ssl.SSLContext:
    context = _ServerNameContext(ssl.PROTOCOL_TLS_CLIENT)
    context.server_name = address.host
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    if mode in VERIFYING:
        context.verify_mode = ssl.CERT_REQUIRED
        context.check_hostname = mode == TlsMode.VERIFY_FULL
        _load_trusted_authorities(context, tls.ca_cert, address.ca_path)
    else:
        context.check_hostname = False  # must be off to change verify_mode
        context.verify_mode = ssl.CERT_NONE
    if tls.client_cert and tls.client_key:
        _load_client_certificate(context, tls.client_cert, tls.client_key, files)
    return context


def _load_trusted_authorities(
    context: ssl.SSLContext, uploaded: str | None, path: str | None
) -> None:
    try:
        if uploaded:
            context.load_verify_locations(cadata=uploaded)
        elif path:
            context.load_verify_locations(cafile=path)
        else:
            context.load_default_certs()
    except (OSError, ValueError) as e:
        source = "The CA certificate" if uploaded else f"The CA file {path} (ssl-ca)"
        raise ConfigurationError(f"{source} can't be read: {e}") from e


def _load_client_certificate(
    context: ssl.SSLContext, certificate: str, key: str, files: PemFiles
) -> None:
    try:
        context.load_cert_chain(
            files.write("client.pem", certificate), files.write("client.key", key)
        )
    except ssl.SSLError as e:
        raise ConfigurationError(
            f"The client certificate and key don't work together: {e}"
        ) from e
