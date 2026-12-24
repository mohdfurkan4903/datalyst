from dataclasses import dataclass
from urllib.parse import parse_qs, unquote, urlsplit

from datalyst.connectors.connection import TlsMode
from datalyst.core.exceptions import ConfigurationError

DEFAULT_PORT = 1521
DEFAULT_TLS_PORT = 2484


@dataclass(frozen=True)
class Address:
    host: str
    port: int
    user: str
    password: str | None
    service: str | None
    sid: str | None
    tls_mode: TlsMode | None

    @classmethod
    def parse(cls, url: str) -> "Address":
        parts = urlsplit(url)
        options = {
            name.lower().replace("-", "_"): values[-1]
            for name, values in parse_qs(parts.query).items()
        }
        tls_mode = _tls_mode(options)
        service = unquote(parts.path.lstrip("/")) or options.get("service_name")
        sid = options.get("sid")
        if not service and not sid:
            raise ConfigurationError(
                "Give the service name, as in oracle://user:password@host:1521/ORCLPDB1 "
                "(or ?sid=ORCL for a database reached by its SID)."
            )
        if not parts.username:
            raise ConfigurationError("Give the user to sign in to Oracle with.")
        default_port = DEFAULT_TLS_PORT if encrypts(tls_mode) else DEFAULT_PORT
        return cls(
            host=parts.hostname or "localhost",
            port=parts.port or default_port,
            user=unquote(parts.username),
            password=unquote(parts.password) if parts.password else None,
            service=None if sid else service,
            sid=sid,
            tls_mode=tls_mode,
        )


def encrypts(mode: TlsMode | None) -> bool:
    return mode not in (None, TlsMode.DISABLE)


def _tls_mode(options: dict[str, str]) -> TlsMode | None:
    if named := options.get("sslmode", "").lower():
        try:
            return TlsMode(named)
        except ValueError as e:
            raise ConfigurationError(
                f"Unknown sslmode '{named}'. Use disable, require, verify-ca or "
                "verify-full."
            ) from e
    if options.get("protocol", "").lower() == "tcps":
        return TlsMode.VERIFY_FULL
    return None
