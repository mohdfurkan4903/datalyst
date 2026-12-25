from dataclasses import dataclass
from urllib.parse import parse_qs, unquote, urlsplit

from datalyst.core.connection import TlsMode
from datalyst.core.exceptions import ConfigurationError

DEFAULT_PORT = 3306

# Our own names, MySQL's (--ssl-mode) and the older ssl=true.
TLS_MODES = {
    **{mode.value: mode for mode in TlsMode},
    "disabled": TlsMode.DISABLE,
    "preferred": TlsMode.PREFER,
    "required": TlsMode.REQUIRE,
    "verify_ca": TlsMode.VERIFY_CA,
    "verify_identity": TlsMode.VERIFY_FULL,
}
SSL_ON = frozenset({"1", "true", "yes", "on", "required"})
SSL_OFF = frozenset({"0", "false", "no", "off"})


@dataclass(frozen=True)
class Address:
    host: str
    port: int
    user: str | None
    password: str | None
    database: str | None
    tls_mode: TlsMode | None = None
    ca_path: str | None = None  # a CA file on this server, from ssl-ca=

    @classmethod
    def parse(cls, url: str) -> "Address":
        parts = urlsplit(url)
        options = {
            name.lower().replace("-", "_"): values[-1]
            for name, values in parse_qs(parts.query).items()
        }
        tls_mode = _tls_mode(options)
        return cls(
            host=parts.hostname or "localhost",
            port=parts.port or DEFAULT_PORT,
            user=unquote(parts.username) if parts.username else None,
            password=unquote(parts.password) if parts.password else None,
            database=unquote(parts.path.lstrip("/")) or None,
            tls_mode=tls_mode,
            ca_path=options.get("ssl_ca"),
        )


def _tls_mode(options: dict[str, str]) -> TlsMode | None:
    named = (options.get("ssl_mode") or options.get("sslmode") or "").lower()
    if named:
        if named not in TLS_MODES:
            raise ConfigurationError(
                f"Unknown ssl-mode '{named}'. Use DISABLED, PREFERRED, REQUIRED, "
                "VERIFY_CA or VERIFY_IDENTITY."
            )
        return TLS_MODES[named]
    ssl = options.get("ssl", "").lower()
    if ssl in SSL_ON:
        return TlsMode.REQUIRE
    if ssl in SSL_OFF:
        return TlsMode.DISABLE
    return TlsMode.VERIFY_CA if options.get("ssl_ca") else None
