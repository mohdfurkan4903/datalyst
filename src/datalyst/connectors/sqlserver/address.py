from dataclasses import dataclass
from urllib.parse import parse_qs, unquote, urlsplit

from datalyst.connectors.connection import TlsMode
from datalyst.core.exceptions import ConfigurationError

DEFAULT_PORT = 1433

# Encryption in an address: ours (sslmode=), and the ODBC/JDBC style
# Encrypt= with TrustServerCertificate=.
MEANS_YES = {"yes", "true", "1", "mandatory", "on"}
MEANS_NO = {"no", "false", "0", "optional", "off"}


@dataclass(frozen=True)
class ServerAddress:
    host: str
    port: int | None  # None: ask the SQL Server Browser for the instance's port
    user: str | None
    password: str | None
    database: str | None
    instance: str | None = None
    tls_mode: TlsMode | None = None
    # The name the certificate must carry, when it isn't the host connected to.
    certificate_host: str | None = None


def parse_address(url: str) -> ServerAddress:
    parts = urlsplit(url)
    options = _read_options(parts.query)
    tls_mode = _tls_mode(options)
    user = unquote(parts.username) if parts.username else None
    if user and "\\" in user:
        raise ConfigurationError(
            "Windows (domain) logins are not supported yet. Use a SQL Server "
            "login, or Microsoft Entra ID sign-in for Azure SQL."
        )
    instance = options.get("instance")
    port_if_not_given = None if instance else DEFAULT_PORT
    return ServerAddress(
        host=parts.hostname or "localhost",
        port=parts.port or port_if_not_given,
        user=user,
        password=unquote(parts.password) if parts.password else None,
        database=unquote(parts.path.lstrip("/")) or None,
        instance=instance,
        tls_mode=tls_mode,
        certificate_host=options.get("hostnameincertificate"),
    )


def _read_options(query: str) -> dict[str, str]:
    """The options by name, however it is written: sslmode, ssl-mode, SSL_MODE."""
    return {
        name.lower().replace("-", "").replace("_", ""): values[-1]
        for name, values in parse_qs(query).items()
    }


def _tls_mode(options: dict[str, str]) -> TlsMode | None:
    if sslmode := options.get("sslmode", "").lower():
        try:
            return TlsMode(sslmode)
        except ValueError as e:
            raise ConfigurationError(
                f"Unknown sslmode '{sslmode}'. Use disable, prefer, require, "
                "verify-ca or verify-full."
            ) from e
    if encrypt := options.get("encrypt", "").lower():
        trust = options.get("trustservercertificate", "").lower() in MEANS_YES
        return _tls_mode_from_encrypt(encrypt, trust_certificate=trust)
    return None


def _tls_mode_from_encrypt(encrypt: str, *, trust_certificate: bool) -> TlsMode:
    if encrypt == "strict":
        raise ConfigurationError(
            "Encrypt=strict (TDS 8) is not supported yet. Use "
            "sslmode=verify-full: the connection is encrypted and the "
            "certificate checked."
        )
    if encrypt in MEANS_YES:
        return TlsMode.REQUIRE if trust_certificate else TlsMode.VERIFY_FULL
    if encrypt in MEANS_NO:
        return TlsMode.PREFER
    raise ConfigurationError(f"Unknown Encrypt value '{encrypt}'. Use yes or no.")
