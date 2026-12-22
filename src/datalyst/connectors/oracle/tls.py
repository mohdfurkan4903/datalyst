"""TLS for Oracle (the TCPS protocol, usually on its own port, 2484)."""

import os
import ssl
import tempfile

from datalyst.connectors.connection import VERIFYING, TlsMode, TlsSettings
from datalyst.core.exceptions import ConfigurationError


class _Context(ssl.SSLContext):
    """Checks the certificate against the database's real host name, also when
    connecting through a tunnel's local port. The driver starts TLS a second
    time when the listener hands the connection to a server process."""

    host: str
    mode: TlsMode

    def wrap_socket(self, sock, *args, **options):
        # Set here, not only once: the driver switches the host name check of
        # the context it is given off, trusting its own instead.
        self.check_hostname = False  # must be off to change verify_mode
        self.verify_mode = (
            ssl.CERT_REQUIRED if self.mode in VERIFYING else ssl.CERT_NONE
        )
        self.check_hostname = self.mode == TlsMode.VERIFY_FULL
        options["server_hostname"] = self.host
        return super().wrap_socket(sock, *args, **options)


def build_context(settings: TlsSettings, mode: TlsMode, host: str) -> ssl.SSLContext:
    context = _Context(ssl.PROTOCOL_TLS_CLIENT)
    context.host, context.mode = host, mode
    if mode not in VERIFYING:
        pass
    elif settings.ca_cert:
        try:
            context.load_verify_locations(cadata=settings.ca_cert)
        except ssl.SSLError as e:
            raise ConfigurationError(f"Could not read the CA certificate: {e}") from e
    else:
        context.load_default_certs()
    if settings.client_cert and settings.client_key:
        _load_client_certificate(context, settings.client_cert, settings.client_key)
    return context


def _load_client_certificate(context: ssl.SSLContext, cert: str, key: str) -> None:
    # Python only reads these from files; they are gone right after.
    with tempfile.TemporaryDirectory(prefix="datalyst-tls-") as folder:
        paths = []
        for name, text in (("cert.pem", cert), ("key.pem", key)):
            path = os.path.join(folder, name)
            with open(os.open(path, os.O_WRONLY | os.O_CREAT, 0o600), "w") as file:
                file.write(text)
            paths.append(path)
        try:
            context.load_cert_chain(*paths, password=lambda: b"")
        except (ssl.SSLError, ValueError) as e:
            raise ConfigurationError(
                "Could not use the client certificate and key: they must belong "
                "together, and the key must not be protected by a passphrase."
            ) from e
