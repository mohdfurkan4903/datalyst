"""Names people choose. Those of data sources are passed around by AI tools, so
they are kept simple, but people may type them as they like."""

import re
import unicodedata
from typing import Annotated, Any

from pydantic import BeforeValidator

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
    kept as "umas-file", and "बिक्री 2026" as "बिक्री-2026"."""
    name = typed.strip()
    if not _SIMPLE.fullmatch(name):
        # Without characters that only change how others look, or can't be seen.
        plain = "".join(c for c in name if unicodedata.category(c) != "Cf")
        plain = letters_of(plain.replace("'", "").replace("’", ""), "-", keep="_")
        name = re.sub(r"-+", "-", plain).strip("-_")[:MAX_NAME_LENGTH].rstrip("-_")
    if not any(unicodedata.category(c)[0] in "LN" for c in name):
        raise ConfigurationError(
            "Give the data source a name with at least one letter or digit."
        )
    if _PERSONAL.fullmatch(name):
        raise ConfigurationError(
            f"The name '{name}' is kept for files attached in chats. Choose another."
        )
    return name


def letters_of(text: str, other: str, keep: str = "") -> str:
    """Lower-case letters and digits, and ``other`` for anything else. Accents are
    dropped ("Café" is cafe); letters of other scripts stay as they are."""
    letters = []
    for char in unicodedata.normalize("NFKC", text).lower():
        base = unicodedata.normalize("NFKD", char)[0]
        if base.isascii():
            letters.append(base if base.isalnum() or base in keep else other)
        else:  # letters, digits, and the vowel signs that belong to them
            letters.append(char if unicodedata.category(char)[0] in "LNM" else other)
    return "".join(letters)


def chat_title(typed: str) -> str:
    return _title(typed, "chat")


def group_name(typed: str) -> str:
    return _title(typed, "group")


def _title(typed: str, thing: str) -> str:
    """The name to keep for a chat or group: any language and emoji, on one line."""
    title = " ".join(typed.split())
    # Control characters and halves of broken emoji, which can't be saved.
    title = "".join(c for c in title if unicodedata.category(c) not in ("Cc", "Cs"))
    title = title.strip()
    if not visible(title):
        raise ConfigurationError(f"Give the {thing} a name.")
    if len(title) > MAX_TITLE_LENGTH:
        raise ConfigurationError(
            f"A {thing}'s name can have at most {MAX_TITLE_LENGTH} characters."
        )
    return title


def visible(text: str) -> bool:
    """Whether there is anything to see in it."""
    return any(_visible(c) for c in text)


def _written(value: Any) -> Any:
    if not isinstance(value, str):
        return value
    return value.replace("\x00", "").strip() if visible(value) else ""


# Something a person wrote: blank, or only characters that can't be seen, is empty.
Written = Annotated[str, BeforeValidator(_written)]


def _visible(character: str) -> bool:
    # The last three are blank although Unicode counts them as letters or symbols.
    return (
        unicodedata.category(character)[0] not in "CZM"
        and character not in "\u2800\u3164\uffa0"
    )
