from typing import Any
from urllib.parse import parse_qsl, unquote, urlencode, urlsplit, urlunsplit

from datalyst.core.connection import CloudProvider, ConnectionSettings, TlsMode
from datalyst.core.exceptions import ConfigurationError

SYSTEM_DATABASES = frozenset({"admin", "config", "local"})


def database_name(url: str) -> str:
    name = unquote(urlsplit(url).path.lstrip("/"))
    if not name:
        raise ConfigurationError(
            "Give the database, as in mongodb://user:password@host:27017/shop. "
            "If the user is kept in another database, add ?authSource=admin."
        )
    return name


def refuse_system_databases(databases: set[str]) -> None:
    if system := SYSTEM_DATABASES & databases:
        raise ConfigurationError(
            f"'{min(system)}' is MongoDB's own database: give the one with your data."
        )


def tls_options(connection: ConnectionSettings) -> dict[str, Any]:
    """The driver's options for the chosen encryption and sign-in."""
    mode = _tls_mode(connection)
    return {**_sign_in_options(connection), **_encryption_options(mode)}


def _tls_mode(connection: ConnectionSettings) -> TlsMode | None:
    """None leaves it to the address."""
    tls = connection.tls
    if tls and tls.mode == TlsMode.PREFER:
        raise ConfigurationError(
            "MongoDB can't choose whether to encrypt: choose disable, require or a "
            "verify mode."
        )
    if tls and tls.mode is not None:
        return tls.mode
    has_certificate = tls and (tls.ca_cert or tls.client_cert)
    return TlsMode.VERIFY_FULL if has_certificate or connection.cloud_auth else None


def _sign_in_options(connection: ConnectionSettings) -> dict[str, Any]:
    """Nothing for a user with a password, who is in the address."""
    has_password = bool(urlsplit(connection.url).password)
    if connection.cloud_auth:
        _check_cloud_sign_in(connection.cloud_auth.provider, has_password)
        return {"authMechanism": "MONGODB-AWS", "authSource": "$external"}
    if connection.tls and connection.tls.client_cert and not has_password:
        return {"authMechanism": "MONGODB-X509", "authSource": "$external"}
    return {}


def _check_cloud_sign_in(provider: CloudProvider, has_password: bool) -> None:
    if provider != CloudProvider.AWS:
        raise ConfigurationError(
            "For MongoDB only AWS IAM sign-in can be chosen here. For Microsoft "
            "Entra ID or Google Cloud, add to the address: "
            "authMechanism=MONGODB-OIDC&authMechanismProperties="
            "ENVIRONMENT:azure,TOKEN_RESOURCE:<audience>"
        )
    if has_password:
        raise ConfigurationError("AWS IAM sign-in takes no password: leave it out.")


def _encryption_options(mode: TlsMode | None) -> dict[str, Any]:
    match mode:
        case None:
            return {}
        case TlsMode.DISABLE:
            return {"tls": False}
        case TlsMode.REQUIRE:
            return {"tls": True, "tlsAllowInvalidCertificates": True}
        case TlsMode.VERIFY_CA:
            return {"tls": True, "tlsAllowInvalidHostnames": True}
        case _:
            return {"tls": True}


def with_host(url: str, host: str) -> str:
    parts = urlsplit(url)
    user, at, _ = parts.netloc.rpartition("@")
    return urlunsplit(parts._replace(netloc=f"{user}{at}{host}"))


def without_option(url: str, name: str) -> str:
    parts = urlsplit(url)
    kept = [
        (option, value)
        for option, value in parse_qsl(parts.query)
        if option.lower() != name
    ]
    return urlunsplit(parts._replace(query=urlencode(kept)))
