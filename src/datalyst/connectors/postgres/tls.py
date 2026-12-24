from datalyst.connectors.connection import (
    VERIFYING,
    ConnectionSettings,
    TlsMode,
    TlsSettings,
)
from datalyst.connectors.pem_files import PemFiles
from datalyst.connectors.postgres.address import Address


def tls_parameters(
    settings: ConnectionSettings, address: Address, files: PemFiles
) -> dict[str, str]:
    """The driver's TLS parameters that replace those in the address."""
    tls = settings.tls or TlsSettings()
    mode = tls.mode
    if settings.cloud_auth and mode in (None, TlsMode.PREFER):
        mode = TlsMode.REQUIRE  # cloud sign-in only works encrypted
    parameters = {}
    if mode is not None:
        parameters["sslmode"] = mode.value
    if tls.ca_cert:
        parameters["sslrootcert"] = files.write("ca.pem", tls.ca_cert)
    elif mode in VERIFYING and "sslrootcert" not in address.parameters:
        # The operating system's trusted CAs, as for public cloud servers.
        parameters["sslrootcert"] = "system"
    if tls.client_cert and tls.client_key:
        parameters["sslcert"] = files.write("client.pem", tls.client_cert)
        parameters["sslkey"] = files.write("client.key", tls.client_key)
    return parameters
