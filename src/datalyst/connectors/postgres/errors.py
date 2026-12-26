import psycopg
from psycopg_pool import PoolTimeout

from datalyst.connectors.tls_errors import explain_tls_problem
from datalyst.core.exceptions import (
    DatabaseUnreachableError,
    QueryExecutionError,
    no_connection,
)

TIMEOUT_MESSAGE = (
    "Query execution was interrupted: it ran longer than the maximum execution time."
)
# The connection failed, or the server is stopping or starting.
CONNECTION_CODES = ("08", "57P0")
SEVERAL_ATTEMPTS = " Multiple connection attempts failed"


def query_failed(error: psycopg.Error) -> QueryExecutionError:
    """The error for a question's query."""
    message = str(error).strip()
    if _is_about_connection(error):
        return no_connection(message) or DatabaseUnreachableError(message)
    if isinstance(error, psycopg.errors.QueryCanceled) and "timeout" in message:
        return QueryExecutionError(TIMEOUT_MESSAGE)
    return QueryExecutionError(message)


def reading_failed(error: psycopg.Error, action: str) -> QueryExecutionError:
    """The error for something Datalyst itself wanted to read."""
    if _is_about_connection(error):
        return no_connection(str(error)) or DatabaseUnreachableError(str(error))
    return QueryExecutionError(f"Could not {action}: {error}")


def _is_about_connection(error: psycopg.Error) -> bool:
    if isinstance(error, PoolTimeout):
        return True
    # Without a code, the driver itself lost the server or never had it.
    return isinstance(error, psycopg.OperationalError) and (
        error.sqlstate is None or error.sqlstate.startswith(CONNECTION_CODES)
    )


def explain_connection_error(error: psycopg.Error) -> str:
    text = " ".join(str(error).split())
    explained = explain_tls_problem(text)
    if explained:
        return explained
    reason = _reason(text).strip()
    if not reason:
        return "Connection failed."
    return reason[:1].upper() + reason[1:]


def _reason(text: str) -> str:
    """The reason alone, without the driver's words around it."""
    if "FATAL:" in text:
        # With several addresses (localhost is 127.0.0.1 and ::1) the server's
        # own reason can be in any attempt; it beats "connection refused".
        server_reason = text.split("FATAL:", 1)[1]
        return server_reason.split(" - host:", 1)[0].split(SEVERAL_ATTEMPTS)[0]
    first_attempt = text.split(SEVERAL_ATTEMPTS)[0]
    return first_attempt.split(" failed: ", 1)[-1]
