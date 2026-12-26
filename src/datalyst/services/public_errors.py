import psycopg

from datalyst.core.exceptions import (
    BUSY,
    DISK_FULL,
    FILES_MISSING,
    UNREACHABLE,
    AuthenticationError,
    ConfigurationError,
    DatabaseBusyError,
    DatabaseUnreachableError,
    DatalystError,
    DiskFullError,
    FilesMissingError,
    LLMError,
    LLMRateLimitedError,
    MetastoreError,
    NoConnectionError,
    NotFoundError,
    PermissionDeniedError,
    QueryExecutionError,
    SpeechToTextError,
    TooBusyError,
    UnsafeQueryError,
    VoiceError,
    brief,
)

STATUS_CODES: list[tuple[type[DatalystError], int]] = [
    (AuthenticationError, 401),
    (PermissionDeniedError, 403),
    (NotFoundError, 404),
    (ConfigurationError, 400),
    (UnsafeQueryError, 400),
    (TooBusyError, 429),
    (NoConnectionError, 503),
    (QueryExecutionError, 422),
    (LLMRateLimitedError, 503),
    (LLMError, 502),
    (VoiceError, 502),
    (MetastoreError, 503),
    (DiskFullError, 507),
]

# Server-side failures get a fixed message: their details (provider responses,
# connection strings, stack traces) stay in the server log.
DATABASE_DOWN = "Datalyst's database is unavailable. Try again in a moment."
SERVER_MESSAGES: list[tuple[type[Exception], str]] = [
    (
        LLMRateLimitedError,
        (
            "The AI model's usage limit was reached. Try again in a few minutes; "
            "if it keeps happening, an admin can check the model's plan or limits."
        ),
    ),
    (
        SpeechToTextError,
        (
            "What you said could not be written down. Try again; if it keeps failing, "
            "an admin can test it under Advanced, Voice."
        ),
    ),
    (
        LLMError,
        (
            "The AI model could not answer. Try again; if it keeps failing, an "
            "admin can check it on the AI model page."
        ),
    ),
    (
        VoiceError,
        (
            "The natural voice did not answer. An admin can test it under Advanced, "
            "Reading aloud."
        ),
    ),
    (DatabaseBusyError, BUSY),
    (DiskFullError, DISK_FULL),
    (FilesMissingError, FILES_MISSING),
    (DatabaseUnreachableError, UNREACHABLE),
    (MetastoreError, DATABASE_DOWN),
    # Raw, these are only ever about Datalyst's own database: connectors turn
    # those of the databases asked about into QueryExecutionError.
    (psycopg.OperationalError, DATABASE_DOWN),
    (psycopg.InterfaceError, DATABASE_DOWN),
]
UNEXPECTED = "Something went wrong on the server. Try again, or ask an admin."


def status_for(error: DatalystError) -> int:
    return next((code for kind, code in STATUS_CODES if isinstance(error, kind)), 500)


def public_message(error: Exception) -> str:
    """What the caller sees for an error: the reason for client errors only."""
    if isinstance(error, DatalystError) and status_for(error) < 500:
        return brief(error)
    return next(
        (text for kind, text in SERVER_MESSAGES if isinstance(error, kind)), UNEXPECTED
    )
