"""What a failure of SQLite means, in words for the person who asked."""

import sqlite3

INTERRUPTED = "interrupted"  # SQLite's whole message when our time limit ended it

# Worded like the other databases: the agent then looks for a changed schema.
MISSING_NAMES = {"no such table: ": "Relation", "no such column: ": "Column"}

UNFINISHED_CHANGES = (
    "The database can't be read right now: another program left unfinished "
    "changes next to it. Open and close it with that program, or let "
    "Datalyst write to its folder."
)

# The first entry with one of its phrases in the message counts.
EXPLANATIONS = (
    (
        ("database is locked",),
        "Another program is writing to the database. Try again in a moment.",
    ),
    (("malformed",), "The database file is damaged: {message}."),
    (
        ("not authorized", "prohibited"),
        "This query uses something that is not allowed here: {message}.",
    ),
    (("too big",), "A value in this query is too large."),
    (("unable to open", "readonly database"), UNFINISHED_CHANGES),
)


def was_interrupted(error: sqlite3.Error) -> bool:
    return str(error) == INTERRUPTED


def explain_error(error: sqlite3.Error, time_limit_seconds: float) -> str:
    message = " ".join(str(error).split())
    lowered = message.lower()
    if lowered == INTERRUPTED:
        return (
            f"The query ran longer than {time_limit_seconds:g} seconds and was stopped."
        )
    for beginning, kind in MISSING_NAMES.items():
        if lowered.startswith(beginning):
            return (
                f'{kind} "{_name_at_start(message[len(beginning) :])}" does not exist.'
            )
    for phrases, explanation in EXPLANATIONS:
        if any(phrase in lowered for phrase in phrases):
            return explanation.format(message=message)
    return message[:1].upper() + message[1:] if message else "The query failed."


def _name_at_start(text: str) -> str:
    """A quoted name comes back with quotes and advice after it."""
    return text.split(" - should ")[0].strip('"')
