import psycopg
from psycopg_pool import PoolTimeout

from datalyst.connectors.connection import explain_tls_problem
from datalyst.core.exceptions import DatabaseUnreachableError, QueryExecutionError

TIMEOUT_MESSAGE = (
    "Query execution was interrupted: it ran longer than the maximum execution time."
)
SEVERAL_ATTEMPTS = " Multiple connection attempts failed"


def query_failed(error: psycopg.Error) -> QueryExecutionError:
    """The error for a question's query."""
    if isinstance(error, PoolTimeout):
        return DatabaseUnreachableError(str(error))
    message = str(error).strip()
    if isinstance(error, psycopg.errors.QueryCanceled) and "timeout" in message:
        return QueryExecutionError(TIMEOUT_MESSAGE)
    return QueryExecutionError(message)


def reading_failed(error: psycopg.Error, action: str) -> QueryExecutionError:
    """The error for something Datalyst itself wanted to read."""
    if isinstance(error, PoolTimeout):
        return DatabaseUnreachableError(str(error))
    return QueryExecutionError(f"Could not {action}: {error}")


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
