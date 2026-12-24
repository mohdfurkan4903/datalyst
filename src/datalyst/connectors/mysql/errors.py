from collections.abc import Iterator
from contextlib import contextmanager

import pymysql

from datalyst.connectors.tls_errors import explain_tls_problem
from datalyst.core.exceptions import reading_failed

# MySQL's ER_QUERY_TIMEOUT and MariaDB's ER_STATEMENT_TIMEOUT.
TIMEOUT_CODES = frozenset({3024, 1969})
TIMEOUT_MESSAGE = (
    "Query execution was interrupted: it ran longer than the maximum execution time."
)


def explain_error(error: pymysql.MySQLError) -> str:
    if error.args and error.args[0] in TIMEOUT_CODES:
        return TIMEOUT_MESSAGE
    # The driver gives a code and a text, or only a text.
    text = str(error.args[1]) if len(error.args) > 1 else str(error)
    explained = explain_tls_problem(text)
    if explained:
        return explained
    text = " ".join(text.split())
    if not text:
        return "Connection failed."
    return text[:1].upper() + text[1:]


@contextmanager
def explain_failure_to(action: str) -> Iterator[None]:
    """For what Datalyst itself reads, such as ``read the tables``."""
    try:
        yield
    except pymysql.MySQLError as e:
        raise reading_failed(explain_error(e), action) from e
