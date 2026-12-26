DISK_FULL = (
    "Datalyst's server has no disk space left, so the file could not be saved. "
    "Nothing is wrong with the file. An admin has to make room first."
)


class DatalystError(Exception):
    # The chat a failed question was kept in, so that the next one can join it.
    conversation_id: int | None = None


class ConfigurationError(DatalystError):
    pass


class NoRowsError(ConfigurationError):
    """A file that can be read, but has nothing below its column names."""

    def __init__(self, filename: str) -> None:
        super().__init__(f"'{filename}' has no data rows.")


class TooBusyError(DatalystError):
    """Refused at once, before too many requests wait for the same thing."""


class UnsupportedDataSourceError(ConfigurationError):
    pass


class UnsafeQueryError(DatalystError):
    pass


class QueryExecutionError(DatalystError):
    pass


class AnswerTooLargeError(QueryExecutionError):
    """Reading on would take too much memory."""

    def __init__(self) -> None:
        super().__init__(
            "The answer is too large to read. Choose fewer columns or rows, or only "
            "the start of long values."
        )


UNREACHABLE = (
    "The database can't be reached right now. Try again in a moment; if it keeps "
    "failing, an admin can check its connection on the Data page."
)
BUSY = "The database is busy with other questions right now. Try again in a moment."
FILES_MISSING = (
    "The files of this source can't be found. An admin can check that every part of "
    "Datalyst is given the same folders: DATALYST__FILES__DIR, and for SQLite files "
    "on the server DATALYST_SQLITE_DIR."
)
# What the connectors say when each connection they may open is in use.
ALL_CONNECTIONS_BUSY = "All database connections are busy, try again."
# How the connectors begin the message when there is no connection at all.
_NO_CONNECTION = (
    "Could not connect to",
    "Could not find the server",
    "Could not look up the address",
    "Can't connect to MySQL server",
    "Connection failed.",
    "Login failed",
    "Access denied for user",
    "Too many connections",
)
# What the databases say when the connection breaks during a query.
_CONNECTION_LOST = (
    "Lost connection to MySQL server",
    "MySQL server has gone away",
    "Server shutdown in progress",
    "Server closed connection",  # SQL Server
    "ORA-03113",
    "ORA-03114",
    "DPY-1001",
)


class NoConnectionError(QueryExecutionError):
    """The query didn't run, or not to its end. It may be right, so there is nothing
    to correct."""

    message: str

    def __init__(self, reason: str) -> None:
        super().__init__(self.message)
        self.reason = reason


class DatabaseUnreachableError(NoConnectionError):
    message = UNREACHABLE


class DatabaseBusyError(NoConnectionError):
    """Other queries use all connections."""

    message = BUSY


class FilesMissingError(NoConnectionError):
    """The folder with a source's files isn't there."""

    message = FILES_MISSING


def query_failed(message: str) -> QueryExecutionError:
    """The error for a question's query that failed with this message."""
    return no_connection(message) or QueryExecutionError(message)


def reading_failed(message: str, action: str) -> QueryExecutionError:
    """The error for something Datalyst itself wanted to read, such as the tables."""
    return no_connection(message) or QueryExecutionError(
        f"Could not {action}: {message}"
    )


def no_connection(message: str) -> NoConnectionError | None:
    """The error when the message is about the connection, and not the query."""
    if ALL_CONNECTIONS_BUSY in message:
        return DatabaseBusyError(message)
    is_lost = any(words in message for words in _CONNECTION_LOST)
    if is_lost or message.startswith(_NO_CONNECTION):
        return DatabaseUnreachableError(message)
    return None


class LLMError(DatalystError):
    pass


class LLMRateLimitedError(LLMError):
    """The model provider refused the call for a rate or usage limit."""


class SpeechToTextError(LLMError):
    """The speech service didn't write down what was said."""


class VoiceError(DatalystError):
    """The natural voice didn't read a text. The browser's own voice still can."""


class DiskFullError(DatalystError):
    """There is no room to store a file. Nothing is wrong with the file."""

    def __init__(self) -> None:
        super().__init__(DISK_FULL)


class MetastoreError(DatalystError):
    pass


class NotFoundError(DatalystError):
    pass


class AuthenticationError(DatalystError):
    pass


class PermissionDeniedError(DatalystError):
    pass


def brief(error: BaseException | str, limit: int = 300) -> str:
    """A short, single-line message that is safe to show to people.

    Drivers and SDKs often put several lines, request dumps or pointers into
    their messages; people need only the first meaningful line.
    """
    text = str(error)
    line = next((part.strip() for part in text.splitlines() if part.strip()), "")
    line = " ".join(line.split())
    return line if len(line) <= limit else line[: limit - 1].rstrip() + "…"
