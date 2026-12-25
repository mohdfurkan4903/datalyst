import os
from pathlib import Path

from datalyst.connectors.pem_files import PemFiles
from datalyst.connectors.postgres.address import Address
from datalyst.core.connection import (
    ENCRYPTING,
    VERIFYING,
    ConnectionSettings,
    TlsMode,
    TlsSettings,
)

DRIVERS_CA_FILE = Path("~/.postgresql/root.crt")


def tls_parameters(
    settings: ConnectionSettings, address: Address, files: PemFiles
) -> dict[str, str]:
    """The driver's TLS parameters that replace those in the address."""
    tls = settings.tls or TlsSettings()
    mode = tls.mode
    if settings.cloud_auth and mode in (None, TlsMode.PREFER):
        mode = _encrypting_mode(address)  # cloud sign-in only works encrypted
    parameters = {}
    if mode is not None:
        parameters["sslmode"] = mode.value
    if tls.ca_cert:
        parameters["sslrootcert"] = files.write("ca.pem", tls.ca_cert)
    elif mode in VERIFYING and "sslrootcert" not in address.parameters:
        # The operating system's trusted CAs, as for public cloud servers.
        parameters["sslrootcert"] = "system"
    elif mode is None and _needs_the_systems_cas(address):
        parameters["sslrootcert"] = "system"
    if tls.client_cert and tls.client_key:
        parameters["sslcert"] = files.write("client.pem", tls.client_cert)
        parameters["sslkey"] = files.write("client.key", tls.client_key)
    return parameters


def _encrypting_mode(address: Address) -> TlsMode:
    named = address.parameters.get("sslmode")
    return TlsMode(named) if named in ENCRYPTING else TlsMode.REQUIRE


def _needs_the_systems_cas(address: Address) -> bool:
    """The driver itself would only look in a file that hardly anyone has."""
    if address.parameters.get("sslmode") != TlsMode.VERIFY_FULL.value:
        return False
    names_cas = "sslrootcert" in address.parameters or "PGSSLROOTCERT" in os.environ
    return not names_cas and not DRIVERS_CA_FILE.expanduser().exists()
