"""Reads the literal part of the MongoDB shell's language: objects, lists,
texts, numbers and constructors such as ``ISODate("2025-01-31")``.

This is a parser, not an interpreter. Nothing in a query is ever run as code:
variables, functions and anything else that isn't a plain value is refused.
"""

import re
import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from bson import Decimal128, Int64, ObjectId, Regex
from bson.errors import BSONError

MAX_DEPTH = 60
EPOCH = datetime(1970, 1, 1, tzinfo=UTC)

_TOKEN = re.compile(
    r"""(?P<space>(?:\s|//[^\n]*|/\*.*?\*/)+)
      | (?P<number>0[xX][0-9a-fA-F]+|(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?)
      | (?P<name>[A-Za-z_$][\w$]*)
      | (?P<text>"(?:[^"\\\n]|\\.)*"|'(?:[^'\\\n]|\\.)*'|`(?:[^`\\]|\\.)*`)
      | (?P<symbol>[{}\[\](),:.;+\-*/])""",
    re.VERBOSE | re.DOTALL,
)
_REGEX = re.compile(r"/((?:[^/\\\n\[]|\\.|\[(?:[^\]\\\n]|\\.)*\])+)/([a-z]*)")
_ESCAPE = re.compile(
    r"\\(u\{[0-9a-fA-F]+\}|u[0-9a-fA-F]{4}|x[0-9a-fA-F]{2}|\n|.)", re.DOTALL
)
_ESCAPES = {"n": "\n", "t": "\t", "r": "\r", "b": "\b", "f": "\f", "0": "\0", "\n": ""}
_CONSTANTS = {"true": True, "false": False, "null": None}


class ShellError(ValueError):
    """The text isn't a query this parser reads."""


class Reader:
    def __init__(self, text: str) -> None:
        self._text = text
        self._at = 0
        self._depth = 0
        self.now = datetime.now(UTC)

    # Tokens -------------------------------------------------------------------

    def _next(self) -> tuple[str, str, int]:
        """The next token's kind, text and end, without moving past it."""
        while True:
            if self._at >= len(self._text):
                return "end", "", self._at
            match = _TOKEN.match(self._text, self._at)
            if match is None:
                raise self.error("Unexpected character")
            if match.lastgroup == "space":
                self._at = match.end()
                continue
            return str(match.lastgroup), match.group(), match.end()

    def peek(self, symbol: str) -> bool:
        kind, text, _ = self._next()
        return kind == "symbol" and text == symbol

    def accept(self, symbol: str) -> bool:
        kind, text, end = self._next()
        if kind == "symbol" and text == symbol:
            self._at = end
            return True
        return False

    def expect(self, symbol: str) -> None:
        if not self.accept(symbol):
            raise self.error(f"Expected '{symbol}'")

    def name(self) -> str:
        kind, text, end = self._next()
        if kind != "name":
            raise self.error("Expected a name")
        self._at = end
        return text

    def at_end(self) -> bool:
        return self._next()[0] == "end"

    def error(self, message: str) -> ShellError:
        rest = self._text[self._at : self._at + 25].split("\n")[0]
        where = f" at '{rest}'" if rest else " at the end"
        return ShellError(f"{message}{where}.")

    # Values -------------------------------------------------------------------

    def arguments(self) -> list[Any]:
        """The values between the brackets of a call."""
        self.expect("(")
        values: list[Any] = []
        while not self.accept(")"):
            values.append(self.value())
            if not self.peek(")"):
                self.expect(",")
        return values

    def value(self) -> Any:
        self._depth += 1
        if self._depth > MAX_DEPTH:
            raise ShellError("The query is nested too deeply.")
        try:
            return self._sum()
        finally:
            self._depth -= 1

    def _sum(self) -> Any:
        left = self._product()
        while True:
            if self.accept("+"):
                left = _calculate(left, self._product(), lambda a, b: a + b)
            elif self.accept("-"):
                left = _calculate(left, self._product(), lambda a, b: a - b)
            else:
                return left

    def _product(self) -> Any:
        left = self._single()
        while True:
            if self.accept("*"):
                left = _calculate(left, self._single(), lambda a, b: a * b)
            elif self.accept("/"):
                left = _calculate(left, self._single(), _divide)
            else:
                return left

    def _single(self) -> Any:
        if self.accept("-"):
            if self.peek("-"):  # also keeps a long row of them from nesting
                raise self.error("Expected a number")
            return _calculate(0, self._single(), lambda a, b: a - b)
        if self.accept("{"):
            return self._object()
        if self.accept("["):
            return self._list()
        if self.accept("("):
            value = self.value()
            self.expect(")")
            return value
        if self.peek("/") and (match := _REGEX.match(self._text, self._at)):
            self._at = match.end()
            return _regex(match[1], match[2])
        kind, text, end = self._next()
        if kind == "text":
            self._at = end
            return self._string(text)
        if kind == "number":
            self._at = end
            return _number(text)
        if kind == "name":
            self._at = end
            return self._named(text)
        raise self.error("Expected a value")

    def _string(self, text: str) -> str:
        if text[0] == "`" and "${" in text:
            raise ShellError("Texts with ${...} in them are not supported.")
        return _ESCAPE.sub(_unescape, text[1:-1])

    def _object(self) -> dict[str, Any]:
        found: dict[str, Any] = {}
        while not self.accept("}"):
            kind, text, end = self._next()
            if kind not in ("name", "text", "number"):
                raise self.error("Expected a field name")
            self._at = end
            key = self._string(text) if kind == "text" else text
            self.expect(":")
            found[key] = self.value()
            if not self.peek("}"):
                self.expect(",")
        return _extended(found)

    def _list(self) -> list[Any]:
        found: list[Any] = []
        while not self.accept("]"):
            found.append(self.value())
            if not self.peek("]"):
                self.expect(",")
        return found

    def _named(self, name: str) -> Any:
        if name in _CONSTANTS:
            return _CONSTANTS[name]
        if name == "new":
            name = self.name()
        if name == "Date" and self.accept("."):
            if self.name() != "now" or self.arguments():
                raise ShellError("Only Date.now() is supported.")
            return _milliseconds(self.now)
        if not self.peek("("):
            raise ShellError(
                f"'{name}' is not a plain value. Variables, functions and "
                "JavaScript are not supported."
            )
        return self._construct(name, self.arguments())

    def _construct(self, name: str, values: list[Any]) -> Any:
        make = _CONSTRUCTORS.get(name)
        try:
            if name in ("Date", "ISODate"):
                return _date(values[0]) if values else self.now
            if make is not None and len(values) == 1:
                return make(values[0])
        except (BSONError, ValueError, TypeError, ArithmeticError, OverflowError) as e:
            raise ShellError(f"{name}(...) has an invalid value: {e}") from e
        raise ShellError(f"{name}(...) is not supported.")


def _unescape(match: re.Match[str]) -> str:
    code = match[1]
    if len(code) > 1:
        point = int(code.strip("ux{}"), 16)
        if point > 0x10FFFF:
            raise ShellError("Invalid character in a text.")
        return chr(point)
    return _ESCAPES.get(code, code)


def _number(text: str) -> int | float:
    if text[:2].lower() == "0x":
        return int(text, 16)
    return int(text) if text.isdigit() else float(text)


def _regex(pattern: str, flags: str) -> Regex:
    if set(flags) - set("imsxu"):
        raise ShellError(f"Unknown regular expression options '{flags}'.")
    return Regex(pattern.replace("\\/", "/"), flags.replace("u", ""))


def _date(value: Any) -> datetime:
    if isinstance(value, datetime):
        return value
    if isinstance(value, int | float) and not isinstance(value, bool):
        return EPOCH + timedelta(milliseconds=value)
    found = datetime.fromisoformat(str(value))
    return found if found.tzinfo else found.replace(tzinfo=UTC)


def _milliseconds(moment: datetime) -> int:
    return int((moment - EPOCH) / timedelta(milliseconds=1))


def _calculate(left: Any, right: Any, how: Callable[[Any, Any], Any]) -> Any:
    numbers = []
    for value in (left, right):
        if isinstance(value, datetime):
            value = _milliseconds(value)
        if isinstance(value, bool) or not isinstance(value, int | float):
            raise ShellError("Only numbers and dates can be calculated with.")
        numbers.append(value)
    return how(*numbers)


def _divide(left: float, right: float) -> float:
    if not right:
        raise ShellError("Division by zero.")
    return left / right


_CONSTRUCTORS: dict[str, Callable[[Any], Any]] = {
    "ObjectId": lambda v: ObjectId(str(v)),
    "ObjectID": lambda v: ObjectId(str(v)),
    "NumberInt": int,
    "Int32": int,
    "NumberLong": lambda v: Int64(int(v)),
    "Long": lambda v: Int64(int(v)),
    "NumberDecimal": lambda v: Decimal128(str(v)),
    "Decimal128": lambda v: Decimal128(str(v)),
    "Double": float,
    "Number": lambda v: _number(str(v).strip()),
    "String": str,
    "UUID": lambda v: uuid.UUID(str(v)),
    "RegExp": lambda v: _regex(str(v), ""),
}
# The same values as "extended JSON" writes them.
_EXTENDED: dict[str, Callable[[Any], Any]] = {
    "$date": _date,
    "$oid": lambda v: ObjectId(str(v)),
    "$numberInt": int,
    "$numberLong": lambda v: Int64(int(v)),
    "$numberDecimal": lambda v: Decimal128(str(v)),
    "$numberDouble": float,
}


def _extended(found: dict[str, Any]) -> Any:
    if len(found) != 1:
        return found
    [(key, value)] = found.items()
    if key not in _EXTENDED or isinstance(value, dict | list):
        return found
    try:
        return _EXTENDED[key](value)
    except (BSONError, ValueError, TypeError, ArithmeticError, OverflowError) as e:
        raise ShellError(f"{key} has an invalid value: {e}") from e
