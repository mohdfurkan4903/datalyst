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
NOT_ALLOWED = 13  # the server's code for a missing right

Hosts = list[tuple[str, int | None]]


def explain_error(error: BaseException, hosts: Hosts) -> str:
    text = " ".join(str(error).split())
    code = error.code if isinstance(error, OperationFailure) else None
    if isinstance(error, ExecutionTimeout) or code in (50, 262):
        return TIMEOUT_MESSAGE
    if code in (18, 8000):
        return (
            "Login failed: the user name or password is wrong, or the user is "
            "kept in another database (add ?authSource=admin)."
        )
    if code == NOT_ALLOWED:
        reason = re.split(r" to execute command|, full error", text)[0]
        return (
            f"This user may not read that ({reason}). Check the database's name "
            "and the user's rights."
        )
    if isinstance(error, OperationFailure):
        return text.split(", full error")[0]
    if explained := explain_tls_problem(text):
        return explained
    where = ", ".join(f"{h}:{p or DEFAULT_PORT}" for h, p in hosts)
    if "nodename nor servname" in text or "Name or service not known" in text:
        return f"Could not find the server '{hosts[0][0]}'."
    if "No address associated" in text or "name resolution" in text:
        return f"Could not find the server '{hosts[0][0]}'."
    if "DNS" in text or "SRV" in text:
        return f"Could not look up the address {hosts[0][0]}: {text}"
    if isinstance(error, ServerSelectionTimeoutError):
        reason = re.split(r" \(configured timeouts|, Timeout:", text)[0]
        return (
            f"Could not connect to {where}: {reason}. Check the host and port, "
            "whether this server needs TLS, and whether it lets this machine in "
            "(Atlas has an IP access list)."
        )
    if "timed out" in text:
        return TIMEOUT_MESSAGE
    return text or type(error).__name__
