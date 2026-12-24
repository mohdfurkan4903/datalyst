import re
from datetime import UTC, datetime, timedelta
from typing import Any

from bson import Regex

from datalyst.connectors.mongodb.shell.errors import ShellError

EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
LAST_CHARACTER = 0x10FFFF
REGEX_OPTIONS = frozenset("imsxu")

ESCAPE = re.compile(
    r"\\(u\{[0-9a-fA-F]+\}|u[0-9a-fA-F]{4}|x[0-9a-fA-F]{2}|\n|.)", re.DOTALL
)
ESCAPED_CHARACTERS = {
    "n": "\n",
    "t": "\t",
    "r": "\r",
    "b": "\b",
    "f": "\f",
    "0": "\0",
    "\n": "",
}


def text_from(quoted: str) -> str:
    if quoted[0] == "`" and "${" in quoted:
        raise ShellError("Texts with ${...} in them are not supported.")
    return ESCAPE.sub(_escaped_character, quoted[1:-1])


def _escaped_character(escape: re.Match[str]) -> str:
    code = escape[1]
    if len(code) == 1:
        return ESCAPED_CHARACTERS.get(code, code)
    number = int(code.strip("ux{}"), 16)
    if number > LAST_CHARACTER:
        raise ShellError("Invalid character in a text.")
    return chr(number)


def number_from(text: str) -> int | float:
    if text[:2].lower() == "0x":
        return int(text, 16)
    return int(text) if text.isdigit() else float(text)


def regex_from(pattern: str, options: str = "") -> Regex:
    if not REGEX_OPTIONS.issuperset(options):
        raise ShellError(f"Unknown regular expression options '{options}'.")
    return Regex(pattern.replace("\\/", "/"), options.replace("u", ""))


def date_from(value: Any) -> datetime:
    """From a date, milliseconds since 1970, or a text such as 2025-01-31."""
    if isinstance(value, datetime):
        return value
    if isinstance(value, int | float) and not isinstance(value, bool):
        return EPOCH + timedelta(milliseconds=value)
    date = datetime.fromisoformat(str(value))
    return date if date.tzinfo else date.replace(tzinfo=UTC)


def milliseconds(moment: datetime) -> int:
    return int((moment - EPOCH) / timedelta(milliseconds=1))
