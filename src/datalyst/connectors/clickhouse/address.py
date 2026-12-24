from dataclasses import dataclass
from urllib.parse import parse_qs, unquote, urlsplit

from datalyst.connectors.connection import TlsMode, TlsSettings
from datalyst.core.exceptions import ConfigurationError

DEFAULT_PORT = 8123
DEFAULT_TLS_PORT = 8443
NATIVE_PORTS = {9000: DEFAULT_PORT, 9440: DEFAULT_TLS_PORT}
CLOUD_HOSTS = (".clickhouse.cloud", ".clickhouse-staging.com")


@dataclass(frozen=True)
class Address:
    host: str
    port: int
    user: str
    password: str
    database: str | None
    tls_mode: TlsMode | None  # None: not encrypted

    @classmethod
    def parse(cls, url: str, tls: TlsSettings | None = None) -> "Address":
        parts = urlsplit(url)
        host = parts.hostname or "localhost"
        if parts.port in NATIVE_PORTS:
            raise ConfigurationError(
                f"Port {parts.port} speaks ClickHouse's native protocol. Use the HTTP "
                f"port instead, usually {NATIVE_PORTS[parts.port]}."
            )
        tls_mode = _tls_mode(host, parts.port, parts.query, tls)
        default_port = DEFAULT_TLS_PORT if tls_mode else DEFAULT_PORT
        return cls(
            host=host,
            port=parts.port or default_port,
            user=unquote(parts.username or "default"),
            password=unquote(parts.password or ""),
            database=unquote(parts.path.lstrip("/")) or None,
            tls_mode=tls_mode,
        )


def _tls_mode(
    host: str, port: int | None, query: str, tls: TlsSettings | None
) -> TlsMode | None:
    options = {
        name.lower(): values[-1].lower() for name, values in parse_qs(query).items()
    }
    chosen = tls.mode if tls else None
    if chosen is None and "sslmode" in options:
        chosen = _mode_named(options["sslmode"])
    if chosen == TlsMode.PREFER:
        raise ConfigurationError(
            "ClickHouse can't choose whether to encrypt: its encrypted "
            "connections use another port (usually 8443). Choose disable, or "
            "require or a verify mode with that port."
        )
    if chosen == TlsMode.DISABLE:
        return None
    if chosen is not None:
        return chosen

    has_certificate = tls is not None and bool(tls.ca_cert or tls.client_cert)
    expects_encryption = (
        options.get("secure") in ("1", "true", "yes")
        or port == DEFAULT_TLS_PORT
        or host.endswith(CLOUD_HOSTS)
        or has_certificate
    )
    return TlsMode.VERIFY_FULL if expects_encryption else None


def _mode_named(name: str) -> TlsMode:
    try:
        return TlsMode(name)
    except ValueError as e:
        raise ConfigurationError(
            f"Unknown sslmode '{name}'. Use disable, require, verify-ca or verify-full."
        ) from e
