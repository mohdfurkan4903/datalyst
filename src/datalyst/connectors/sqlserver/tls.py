"""TLS for SQL Server connections.

SQL Server (TDS 7.x) starts TLS inside its own pre-login packets, so the
driver, python-tds, does the handshake itself with a pyOpenSSL context. Its
own context only knows "verify against this CA file", checks host names
loosely and offers no way to encrypt without verifying. Datalyst builds the
context instead and checks the certificate and host name in the handshake's
verify callback, so the handshake fails, and no password is sent, when the
server is not the one expected.

python-tds asks ``pytds.tls.create_context(cafile)`` for its context whenever
``cafile`` is set. ``route_context_requests()`` wraps that function once: a ``cafile`` that
names a context registered here gets that context, anything else gets the
original behaviour. The registered name is only a key, never a file.
"""

import threading
import uuid
from collections.abc import Callable

import pytds.tls
from OpenSSL import SSL, crypto

from datalyst.connectors.sqlserver.certificate_authorities import (
    trust_system_authorities,
    trust_uploaded_authorities,
)
from datalyst.connectors.sqlserver.certificate_names import matches_hostname

KEY_PREFIX = "datalyst-tls:"
# X509_V_ERR_* codes from OpenSSL's x509_vfy.h.
VERIFY_ERRORS = {
    2: "the certificate of its issuer could not be found",
    9: "the certificate is not valid yet",
    10: "the certificate has expired",
    18: "the certificate is self-signed",
    19: "the certificate chain ends in a self-signed CA that is not trusted",
    20: "its issuer's certificate is not trusted",
    21: "it could not be checked against a trusted CA",
}

_contexts: dict[str, SSL.Context] = {}
_lock = threading.Lock()
_problem = threading.local()


def route_context_requests() -> None:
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


def register_context(context: SSL.Context) -> str:
    route_context_requests()
    key = f"{KEY_PREFIX}{uuid.uuid4().hex}"
    _contexts[key] = context
    return key


def unregister_context(key: str) -> None:
    _contexts.pop(key, None)


def encrypting_context() -> SSL.Context:
    """Encrypts without checking who answers."""
    context = _client_context()
    context.set_verify(SSL.VERIFY_NONE, lambda *_: True)
    return context


def verifying_context(ca_pem: str | None, server_name: str | None) -> SSL.Context:
    """Encrypts, and refuses a server whose certificate isn't signed by a trusted
    CA: the uploaded one when given, else one of the operating system's. The
    certificate must also name ``server_name``, when given: the database's real
    host, not the local end of an SSH tunnel."""
    context = _client_context()
    if ca_pem:
        trust_uploaded_authorities(context, ca_pem)
    else:
        trust_system_authorities(context)
    context.set_verify(
        SSL.VERIFY_PEER | SSL.VERIFY_FAIL_IF_NO_PEER_CERT,
        _certificate_check(server_name),
    )
    return context


def take_tls_problem() -> str | None:
    """Why the last handshake on this thread was refused, once."""
    message = getattr(_problem, "message", None)
    _problem.message = None
    return message


def clear_tls_problem() -> None:
    _problem.message = None


def _client_context() -> SSL.Context:
    context = SSL.Context(SSL.TLS_CLIENT_METHOD)
    context.set_min_proto_version(SSL.TLS1_2_VERSION)
    return context


def _certificate_check(server_name: str | None) -> Callable[..., bool]:
    """What OpenSSL calls for each certificate of the chain. It has no way to say
    why a certificate was refused, so the reason is kept for ``take_tls_problem``."""

    def check(
        _connection: SSL.Connection,
        certificate: crypto.X509,
        error_code: int,
        depth: int,
        is_trusted: int,
    ) -> bool:
        if not is_trusted:
            _problem.message = _explain_verify_error(error_code)
            return False
        is_the_servers_own = depth == 0
        if server_name is None or not is_the_servers_own:
            return True
        if matches_hostname(certificate.to_cryptography(), server_name):
            return True
        _problem.message = (
            f"The server's certificate is not for '{server_name}', the host "
            "Datalyst connects to. Use the name the certificate was issued "
            "for, or choose verify-ca to skip the name check."
        )
        return False

    return check


def _explain_verify_error(code: int) -> str:
    detail = VERIFY_ERRORS.get(code, f"OpenSSL error {code}")
    return (
        f"The server's certificate is not trusted: {detail}. Upload the CA that "
        "signed it, or choose require to encrypt without checking."
    )
