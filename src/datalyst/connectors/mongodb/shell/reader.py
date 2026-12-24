import re
from collections.abc import Callable, Iterable
from datetime import UTC, datetime
from typing import Any

from datalyst.connectors.mongodb.shell.arithmetic import (
    add,
    divide,
    multiply,
    subtract,
)
from datalyst.connectors.mongodb.shell.constructors import (
    construct,
    from_extended_json,
)
from datalyst.connectors.mongodb.shell.errors import ShellError
from datalyst.connectors.mongodb.shell.literals import (
    milliseconds,
    number_from,
    regex_from,
    text_from,
)
from datalyst.connectors.mongodb.shell.tokens import Tokens

MAX_DEPTH = 60
REGEX = re.compile(r"/((?:[^/\\\n\[]|\\.|\[(?:[^\]\\\n]|\\.)*\])+)/([a-z]*)")
CONSTANTS = {"true": True, "false": False, "null": None}


class Reader(Tokens):
    """Reads values. Each method moves past what it returns."""

    def __init__(self, query: str) -> None:
        super().__init__(query)
        self._depth = 0
        self.now = datetime.now(UTC)

    def arguments(self) -> list[Any]:
        """The values between the brackets of a call."""
        self.expect("(")
        return self._values_until(")")

    def value(self) -> Any:
        self._depth += 1
        if self._depth > MAX_DEPTH:
            raise ShellError("The query is nested too deeply.")
        try:
            return self._sum()
        finally:
            self._depth -= 1

    def _values_until(self, closing: str) -> list[Any]:
        values: list[Any] = []
        while not self.accept(closing):
            values.append(self.value())
            self._expect_comma_before(closing)
        return values

    def _expect_comma_before(self, closing: str) -> None:
        """The last item needs none."""
        if not self.peek(closing):
            self.expect(",")

    def _sum(self) -> Any:
        return self._calculation(self._product, {"+": add, "-": subtract})

    def _product(self) -> Any:
        return self._calculation(self._single_value, {"*": multiply, "/": divide})

    def _calculation(
        self,
        read_operand: Callable[[], Any],
        operations: dict[str, Callable[[Any, Any], Any]],
    ) -> Any:
        """Operands with operations between them, from left to right."""
        result = read_operand()
        while symbol := self._accept_any(operations):
            calculate = operations[symbol]
            result = calculate(result, read_operand())
        return result

    def _accept_any(self, symbols: Iterable[str]) -> str | None:
        for symbol in symbols:
            if self.accept(symbol):
                return symbol
        return None

    def _single_value(self) -> Any:
        if self.accept("-"):
            return self._negative_number()
        if self.accept("{"):
            return from_extended_json(self._object())
        if self.accept("["):
            return self._values_until("]")
        if self.accept("("):
            value = self.value()
            self.expect(")")
            return value
        if self.peek("/") and (regex := self.take_match(REGEX)):
            return regex_from(pattern=regex[1], options=regex[2])

        token = self.next_token()
        if token.kind not in ("text", "number", "name"):
            raise self.error("Expected a value")
        self.move_past(token)
        if token.kind == "text":
            return text_from(token.text)
        if token.kind == "number":
            return number_from(token.text)
        return self._named_value(token.text)

    def _negative_number(self) -> Any:
        if self.peek("-"):  # also keeps a long row of them from nesting
            raise self.error("Expected a number")
        return subtract(0, self._single_value())

    def _object(self) -> dict[str, Any]:
        members: dict[str, Any] = {}
        while not self.accept("}"):
            name = self._member_name()
            self.expect(":")
            members[name] = self.value()
            self._expect_comma_before("}")
        return members

    def _member_name(self) -> str:
        token = self.next_token()
        if token.kind not in ("name", "text", "number"):
            raise self.error("Expected a field name")
        self.move_past(token)
        return text_from(token.text) if token.kind == "text" else token.text

    def _named_value(self, name: str) -> Any:
        """true, null, ISODate("..."), new Date() and the like."""
        if name in CONSTANTS:
            return CONSTANTS[name]
        if name == "new":
            name = self.name()
        if name == "Date" and self.accept("."):
            return self._current_milliseconds()
        if not self.peek("("):
            raise ShellError(
                f"'{name}' is not a plain value. Variables, functions and "
                "JavaScript are not supported."
            )
        return construct(name, self.arguments(), self.now)

    def _current_milliseconds(self) -> int:
        if self.name() != "now" or self.arguments():
            raise ShellError("Only Date.now() is supported.")
        return milliseconds(self.now)
