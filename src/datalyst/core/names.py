"""Names of data sources. AI tools pass them around, so they are kept simple,
but people may type them as they like."""

import re
import unicodedata

from datalyst.core.exceptions import ConfigurationError

MAX_NAME_LENGTH = 63
_SIMPLE = re.compile(r"[a-z0-9][a-z0-9_-]{0,62}")
_PERSONAL = re.compile(r"uploads-\d+")


def personal_name(user_id: int) -> str:
    """The source that holds the files a user attaches in chats."""
    return f"uploads-{user_id}"


def chosen_name(typed: str) -> str:
    """The name to keep for a source someone called ``typed``: "Uma's File" is
    kept as "umas-file"."""
    name = typed.strip()
    if not _SIMPLE.fullmatch(name):
        plain = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
        plain = plain.replace("'", "").lower()
        name = re.sub(r"[^a-z0-9_]+", "-", plain).strip("-_")
        name = name[:MAX_NAME_LENGTH].rstrip("-_")
    if not name:
        raise ConfigurationError(
            "Give the data source a name with at least one letter (a-z) or digit."
        )
    if _PERSONAL.fullmatch(name):
        raise ConfigurationError(
            f"The name '{name}' is kept for files attached in chats. Choose another."
        )
    return name
