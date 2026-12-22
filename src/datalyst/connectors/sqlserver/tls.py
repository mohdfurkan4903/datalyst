"""TLS for SQL Server connections.

SQL Server (TDS 7.x) starts TLS inside its own pre-login packets, so the
driver, python-tds, does the handshake itself with a pyOpenSSL context. Its
own context only knows "verify against this CA file", checks host names
loosely and offers no way to encrypt without verifying. Datalyst builds the
context instead and checks the certificate and host name in the handshake's
verify callback, so the handshake fails, and no password is sent, when the
server is not the one expected.

python-tds asks ``pytds.tls.create_context(cafile)`` for its context whenever
``cafile`` is set. ``install()`` wraps that function once: a ``cafile`` that
names a context registered here gets that context, anything else gets the
original behaviour. The registered name is only a key, never a file.
"""

import ipaddress
import os
import ssl
import threading
import uuid
from collections.abc import Iterator

import pytds.tls
from cryptography import x509
from cryptography.x509.oid import NameOID
from OpenSSL import SSL, crypto

from datalyst.core.exceptions import ConfigurationError

KEY_PREFIX = "datalyst-tls:"
_contexts: dict[str, SSL.Context] = {}
_lock = threading.Lock()
_problem = threading.local()


def install() -> None:
    """Route python-tds's context requests through the registry (idempotent)."""
    with _lock:
        if getattr(pytds.tls.create_context, "_datalyst", False):
            return
        original = pytds.tls.create_context

        def create_context(cafile: str) -> SSL.Context:
            context = _contexts.get(cafile)
            return context if context is not None else original(cafile)

        create_context._datalyst = True  # type: ignore[attr-defined]
        pytds.tls.create_context = create_context


def register(context: SSL.Context) -> str:
    install()
    key = f"{KEY_PREFIX}{uuid.uuid4().hex}"
    _contexts[key] = context
    return key


def unregister(key: str) -> None:
    _contexts.pop(key, None)


def build_context(
    *, verify: bool, check_hostname: bool, server_name: str, ca_pem: str | None
) -> SSL.Context:
    """A client context for TLS 1.2 or later.

    ``verify``: the chain must lead to a trusted CA, the uploaded one when
    given, else the operating system's. ``check_hostname``: the certificate
    must also name ``server_name``, the database's real host (not the local
    end of an SSH tunnel).
    """
    context = SSL.Context(SSL.TLS_CLIENT_METHOD)
    context.set_min_proto_version(SSL.TLS1_2_VERSION)
    if not verify:
        context.set_verify(SSL.VERIFY_NONE, lambda *_: True)
        return context

    store = context.get_cert_store()
    if ca_pem:
        loaded = 0
        for cert in _pem_certificates(ca_pem):
            store.add_cert(cert)
            loaded += 1
        if not loaded:
            raise ConfigurationError("The CA certificate is not a PEM certificate.")
    else:
        _load_system_cas(context)

    def check(_conn, cert: crypto.X509, error: int, depth: int, ok: int) -> bool:
        if not ok:
            _problem.message = _verify_error(error)
            return False
        if (
            depth == 0
            and check_hostname
            and not matches_hostname(cert.to_cryptography(), server_name)
        ):
            _problem.message = (
                f"The server's certificate is not for '{server_name}', the host "
                "Datalyst connects to. Use the name the certificate was issued "
                "for, or choose verify-ca to skip the name check."
            )
            return False
        return True

    context.set_verify(SSL.VERIFY_PEER | SSL.VERIFY_FAIL_IF_NO_PEER_CERT, check)
    return context


def take_problem() -> str | None:
    """Why the last handshake on this thread was refused, once."""
    message = getattr(_problem, "message", None)
    _problem.message = None
    return message


def clear_problem() -> None:
    _problem.message = None


def matches_hostname(cert: x509.Certificate, host: str) -> bool:
    """RFC 6125 matching: subjectAltName DNS names (a wildcard only as the whole
    left-most label) and IP addresses; the common name only for a certificate
    without DNS names, as SQL Server's own drivers allow."""
    host = host.rstrip(".").lower()
    try:
        address = ipaddress.ip_address(host.strip("[]"))
    except ValueError:
        address = None
    try:
        names = cert.extensions.get_extension_for_class(
            x509.SubjectAlternativeName
        ).value
    except x509.ExtensionNotFound:
        names = None

    if address is not None:
        return bool(names) and address in names.get_values_for_type(x509.IPAddress)
    if names is not None:
        dns_names = names.get_values_for_type(x509.DNSName)
        if dns_names:
            return any(_dns_match(pattern, host) for pattern in dns_names)
    return any(
        _dns_match(str(attribute.value), host)
        for attribute in cert.subject.get_attributes_for_oid(NameOID.COMMON_NAME)
    )


def _dns_match(pattern: str, host: str) -> bool:
    pattern = pattern.rstrip(".").lower()
    if not pattern:
        return False
    if pattern.startswith("*."):
        suffix = pattern[1:]  # ".example.com"
        first, _, rest = host.partition(".")
        # One whole label, and never a bare top-level or public-suffix-like name.
        return bool(first) and f".{rest}" == suffix and suffix.count(".") >= 2
    return "*" not in pattern and pattern == host


def _pem_certificates(pem: str) -> Iterator[crypto.X509]:
    marker = "-----END CERTIFICATE-----"
    for block in pem.split(marker)[:-1]:
        text = block[block.find("-----BEGIN CERTIFICATE-----") :] + marker
        try:
            yield crypto.load_certificate(crypto.FILETYPE_PEM, text.encode())
        except crypto.Error as e:
            raise ConfigurationError(
                "The CA certificate could not be read as PEM."
            ) from e


def _load_system_cas(context: SSL.Context) -> None:
    """The operating system's trusted CAs. pyOpenSSL's bundled OpenSSL may not
    know where they are, so use the paths Python's own ssl module uses, then
    certifi's bundle."""
    paths = ssl.get_default_verify_paths()
    loaded = False
    for cafile in (os.environ.get("SSL_CERT_FILE"), paths.cafile, paths.openssl_cafile):
        if cafile and os.path.isfile(cafile):
            context.load_verify_locations(cafile)
            loaded = True
            break
    for capath in (os.environ.get("SSL_CERT_DIR"), paths.capath, paths.openssl_capath):
        if capath and os.path.isdir(capath):
            context.load_verify_locations(None, capath)
            loaded = True
            break
    if not loaded:
        try:
            import certifi
        except ImportError as e:
            raise ConfigurationError(
                "No trusted CA certificates found on this server: upload the "
                "database's CA certificate."
            ) from e
        context.load_verify_locations(certifi.where())


def _verify_error(code: int) -> str:
    # X509_V_ERR_* codes from OpenSSL's x509_vfy.h.
    known = {
        2: "the certificate of its issuer could not be found",
        10: "the certificate has expired",
        9: "the certificate is not valid yet",
        18: "the certificate is self-signed",
        19: "the certificate chain ends in a self-signed CA that is not trusted",
        20: "its issuer's certificate is not trusted",
        21: "it could not be checked against a trusted CA",
    }
    detail = known.get(code, f"OpenSSL error {code}")
    return (
        f"The server's certificate is not trusted: {detail}. Upload the CA that "
        "signed it, or choose require to encrypt without checking."
    )
