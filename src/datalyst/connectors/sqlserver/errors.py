import socket

import pytds
from OpenSSL import SSL

from datalyst.connectors.connection import explain_tls_problem
from datalyst.connectors.sqlserver.tls import take_tls_problem

TIMEOUT_MESSAGE = (
    "Query execution was interrupted: it ran longer than the maximum execution time."
)
ERRORS = (pytds.Error, OSError, SSL.Error)


def explain_error(error: BaseException, host: str, *, uses_tls: bool) -> str:
    if problem := take_tls_problem():
        return problem
    if isinstance(error, TimeoutError):
        return TIMEOUT_MESSAGE
    if isinstance(error, ConnectionRefusedError):
        return (
            f"Could not connect to {host}: the server refused the "
            "connection. Check the host and port, and that SQL Server accepts "
            "TCP connections."
        )
    if isinstance(error, socket.gaierror):
        return f"Could not find the server '{host}'."
    if isinstance(error, SSL.Error):
        text = str(error)
        return explain_tls_problem(text) or f"TLS handshake failed: {text}"
    text = server_text(error)
    if explained := explain_tls_problem(text):
        return explained
    if "encryption" in text.lower() and not uses_tls:
        return "The server requires encryption: choose a TLS mode other than disable."
    if not text:
        return "Connection failed."
    return text[0].upper() + text[1:]


def server_text(error: BaseException) -> str:
    """Every message the server sent, once each: a failed login says first why
    ("Cannot open database ...") and then only "Login failed"."""
    message = error.args[0] if error.args else None
    if not isinstance(message, str) or not message:
        message = str(error)
    text = " ".join(message.split())
    # Some errors arrive as the same message twice, with a space in between.
    middle = len(text) // 2
    first_half, second_half = text[:middle], text[middle + 1 :]
    return first_half if first_half == second_half else text
