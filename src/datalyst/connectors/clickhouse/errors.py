import re

import urllib3
from clickhouse_connect.driver.exceptions import ClickHouseError

from datalyst.connectors.clickhouse.address import Address
from datalyst.connectors.connection import explain_tls_problem

ERRORS = (ClickHouseError, urllib3.exceptions.HTTPError, OSError)
TIMEOUT_MESSAGE = (
    "Query execution was interrupted: it ran longer than the maximum execution time."
)

# The server's error numbers.
TIMED_OUT = (159, 160)
LOGIN_FAILED = (192, 193, 194, 516)
UNKNOWN_DATABASE = 81
UNKNOWN_TABLE = 60
UNKNOWN_COLUMN = (10, 16, 47)
OUT_OF_MEMORY = 241

TABLE_NAME = re.compile(r"(?:identifier|Table) [`'\"]?([^\s`'\"]+)")
COLUMN_NAME = re.compile(r"(?:identifier|columns)[:s]* [`'\"]?([^\s`'\"]+)")


def explain_error(error: BaseException, address: Address, database: str) -> str:
    """``database`` is the one that queries were sent to."""
    code, text = _server_error(error)
    if code in TIMED_OUT or "Read timed out" in text:
        return TIMEOUT_MESSAGE
    if code is None:
        return _explain_driver_error(text, address)
    if code in LOGIN_FAILED:
        return "Login failed: the user name or password is wrong."
    if code == UNKNOWN_DATABASE:
        return f"The server {address.host}:{address.port} has no database '{database}'."
    # Worded like the other databases, so a changed schema is recognised.
    if code == UNKNOWN_TABLE:
        return f"relation {_first_match(TABLE_NAME, text)} does not exist. {text}"
    if code in UNKNOWN_COLUMN:
        return f"column {_first_match(COLUMN_NAME, text)} does not exist. {text}"
    if code == OUT_OF_MEMORY:
        return f"The query needs more memory than the server allows. {text}"
    return text


def _server_error(error: BaseException) -> tuple[int | None, str]:
    """ClickHouse's error number and its text, without the driver's own words
    around it and the server's version. No number: the server didn't answer, or
    the driver failed."""
    text = " ".join(str(error).split())
    found = re.search(r"Code: (\d+)\. DB::Exception: (.*)", text)
    if not found:
        return None, text or type(error).__name__
    code, message = found.groups()
    return int(code), re.sub(r"\s*\(version [^()]*(\([^()]*\))?\s*\).*$", "", message)


def _first_match(pattern: re.Pattern[str], text: str) -> str:
    found = pattern.search(text)
    return found[1] if found else ""


def _explain_driver_error(text: str, address: Address) -> str:
    if "AggregateFunction" in text:
        return (
            "This column holds half-finished aggregates, not values. Finish them "
            "with the matching -Merge function, such as countMerge(column)."
        )
    if tls_problem := explain_tls_problem(text):
        return tls_problem
    if "NameResolutionError" in text or "Failed to resolve" in text:
        return f"Could not find the server '{address.host}'."

    reason = "connection refused" if "Connection refused" in text else text.rstrip(".")
    if address.tls_mode:
        hint = "Check the port: encrypted connections use their own, usually 8443."
    else:
        hint = "Check the host and port, and whether this port needs TLS."
    return f"Could not connect to {address.host}:{address.port}: {reason}. {hint}"
