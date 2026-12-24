import re
import socket

import oracledb

from datalyst.connectors.oracle.address import Address
from datalyst.connectors.tls_errors import explain_tls_problem

ERRORS = (oracledb.Error, OSError)
TIMEOUT_MESSAGE = (
    "Query execution was interrupted: it ran longer than the maximum execution time."
)
TIMEOUT_CODES = ("DPY-4024", "ORA-01013", "ORA-03156")
LOGIN_PROBLEMS = {
    "ORA-01017": "Login failed: the user name or password is wrong.",
    "ORA-28000": "Login failed: the account is locked.",
    "ORA-28001": "Login failed: the password has expired.",
}
OLD_PASSWORD_CODES = ("DPY-3015", "DPY-4015")
OLD_SERVER_CODE = "DPY-3010"
UNKNOWN_TABLE_CODE = "ORA-00942"
UNKNOWN_COLUMN_CODE = "ORA-00904"
NO_CONNECTION_CODES = ("DPY-6005", "DPY-6000", "DPY-4011", "DPY-6010")


def explain_error(error: BaseException, address: Address, *, encrypted: bool) -> str:
    code, text = code_and_text(error)
    # Older servers (18c) don't answer the request to stop, so the driver
    # gives up on the connection as well.
    gave_up = "recovering from previous socket timeout" in text
    if gave_up or code in TIMEOUT_CODES:
        return TIMEOUT_MESSAGE
    if code in LOGIN_PROBLEMS:
        return LOGIN_PROBLEMS[code]
    if isinstance(error, socket.gaierror):
        return f"Could not find the server '{address.host}'."
    explained = (
        _explain_refused_sign_in(code, text, address)
        or _explain_unknown_name(code, text)
        or explain_tls_problem(text)
    )
    if explained:
        return explained
    if code in NO_CONNECTION_CODES:
        return _explain_no_connection(text, address, encrypted)
    return f"{text} ({code})" if code else text


def code_and_text(error: BaseException) -> tuple[str, str]:
    """The error's code and its text, without the code and the help link."""
    details = error.args[0] if error.args else None
    code = getattr(details, "full_code", "") or ""
    text = str(getattr(details, "message", None) or error)
    text = " ".join(
        line for line in text.splitlines() if not line.startswith("Help:")
    ).strip()
    return code, text.removeprefix(f"{code}:").strip() or type(error).__name__


def _explain_refused_sign_in(code: str, text: str, address: Address) -> str | None:
    if "is not registered with the listener" in text:
        return (
            f"The server {address.host}:{address.port} does not know the database "
            f"'{address.service or address.sid}'."
        )
    if code in OLD_PASSWORD_CODES or "password verifier" in text:
        return (
            "This user's password is stored in an old format the driver can't "
            "use. Set the password again on the server."
        )
    if code == OLD_SERVER_CODE:
        return "This Oracle version is too old: 12.1 or later is needed."
    return None


def _explain_unknown_name(code: str, text: str) -> str | None:
    """Worded like the other databases, so a changed schema is recognised."""
    if code == UNKNOWN_TABLE_CODE:
        table = re.search(r'"[^"]+"(?:\."[^"]+")?', text)
        return (
            f"relation {table.group() if table else 'or view'} does not exist, or "
            "the user may not read it. Names in mixed case need double quotes."
        )
    if code == UNKNOWN_COLUMN_CODE:
        return f"column {text.split(':')[0]} does not exist"
    return None


def _explain_no_connection(text: str, address: Address, encrypted: bool) -> str:
    hint = (
        "Check the port: encrypted connections use their own, usually 2484."
        if encrypted
        else "Check the host and port, and whether this port needs TLS."
    )
    reason = re.sub(r"^cannot connect to database \(CONNECTION_ID=.*?\)\.\s*", "", text)
    return (
        f"Could not connect to {address.host}:{address.port}: {reason.rstrip('.')}. "
        f"{hint}"
    )
