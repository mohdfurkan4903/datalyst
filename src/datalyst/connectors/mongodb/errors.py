import re

from pymongo.errors import (
    ExecutionTimeout,
    OperationFailure,
    PyMongoError,
    ServerSelectionTimeoutError,
)

from datalyst.connectors.tls_errors import explain_tls_problem

DEFAULT_PORT = 27017
TIMEOUT_MESSAGE = (
    "Query execution was interrupted: it ran longer than the maximum execution time."
)
ERRORS = (PyMongoError, OSError)
# The server's codes.
NOT_ALLOWED = 13
LOGIN_FAILED = (18, 8000)
TOOK_TOO_LONG = (50, 262)

NAME_NOT_FOUND = (
    "nodename nor servname",
    "Name or service not known",
    "No address associated",
    "name resolution",
)

Hosts = list[tuple[str, int | None]]


def explain_error(error: BaseException, hosts: Hosts) -> str:
    text = " ".join(str(error).split())
    if isinstance(error, OperationFailure):
        return _explain_refusal(error, text)
    if explained := explain_tls_problem(text):
        return explained
    return _explain_no_connection(error, text, hosts)


def _explain_refusal(error: OperationFailure, text: str) -> str:
    """The server answered, but didn't do what it was asked."""
    if isinstance(error, ExecutionTimeout) or error.code in TOOK_TOO_LONG:
        return TIMEOUT_MESSAGE
    if error.code in LOGIN_FAILED:
        return (
            "Login failed: the user name or password is wrong, or the user is "
            "kept in another database (add ?authSource=admin)."
        )
    if error.code == NOT_ALLOWED:
        reason = re.split(r" to execute command|, full error", text)[0]
        return (
            f"This user may not read that ({reason}). Check the database's name "
            "and the user's rights."
        )
    return text.split(", full error")[0]


def _explain_no_connection(error: BaseException, text: str, hosts: Hosts) -> str:
    if any(sign in text for sign in NAME_NOT_FOUND):
        return f"Could not find the server '{hosts[0][0]}'."
    if "DNS" in text or "SRV" in text:
        return f"Could not look up the address {hosts[0][0]}: {text}"
    if isinstance(error, ServerSelectionTimeoutError):
        addresses = ", ".join(f"{host}:{port or DEFAULT_PORT}" for host, port in hosts)
        reason = re.split(r" \(configured timeouts|, Timeout:", text)[0]
        return (
            f"Could not connect to {addresses}: {reason}. Check the host and port, "
            "whether this server needs TLS, and whether it lets this machine in "
            "(Atlas has an IP access list)."
        )
    if "timed out" in text:
        return TIMEOUT_MESSAGE
    return text or type(error).__name__
