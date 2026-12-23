"""Names people choose. Those of data sources are passed around by AI tools, so
they are kept simple, but people may type them as they like."""

import re
import unicodedata

from datalyst.core.exceptions import ConfigurationError

MAX_NAME_LENGTH = 63
MAX_TITLE_LENGTH = 80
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


def chat_title(typed: str) -> str:
    """The name to keep for a chat: any language and emoji, on one line."""
    title = " ".join(typed.split())
    # Control characters and halves of broken emoji, which can't be saved.
    title = "".join(c for c in title if unicodedata.category(c) not in ("Cc", "Cs"))
    title = title.strip()
    if not any(_visible(c) for c in title):
        raise ConfigurationError("Give the chat a name.")
    if len(title) > MAX_TITLE_LENGTH:
        raise ConfigurationError(
            f"A chat's name can have at most {MAX_TITLE_LENGTH} characters."
        )
    return title


def _visible(character: str) -> bool:
    # The last three are blank although Unicode counts them as letters or symbols.
    return (
        unicodedata.category(character)[0] not in "CZM"
        and character not in "\u2800\u3164\uffa0"
    )
