class DatalystError(Exception):
    # The chat a failed question was kept in, so that the next one can join it.
    conversation_id: int | None = None


class ConfigurationError(DatalystError):
    pass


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
# How the connectors begin the message when there is no connection at all.
_NO_CONNECTION = (
    "Could not connect to",
    "Could not find the server",
    "Could not look up the address",
    "Can't connect to MySQL server",
    "Connection failed.",
)


class DatabaseUnreachableError(QueryExecutionError):
    """There is no connection to the database, so another query can't help."""

    def __init__(self, reason: str) -> None:
        super().__init__(UNREACHABLE)
        self.reason = reason


def query_failed(message: str) -> QueryExecutionError:
    """The error for a question's query that failed with this message."""
    if message.startswith(_NO_CONNECTION):
        return DatabaseUnreachableError(message)
    return QueryExecutionError(message)


def reading_failed(message: str, action: str) -> QueryExecutionError:
    """The error for something Datalyst itself wanted to read, such as the tables."""
    if message.startswith(_NO_CONNECTION):
        return DatabaseUnreachableError(message)
    return QueryExecutionError(f"Could not {action}: {message}")


class LLMError(DatalystError):
    pass


class LLMRateLimitedError(LLMError):
    """The model provider refused the call for a rate or usage limit."""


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
