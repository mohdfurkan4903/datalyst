import re
from typing import NamedTuple

from datalyst.connectors.mongodb.shell.errors import ShellError

SHOWN_IN_ERRORS = 25

TOKEN = re.compile(
    r"""(?P<space>(?:\s|//[^\n]*|/\*.*?\*/)+)
      | (?P<number>0[xX][0-9a-fA-F]+|(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?)
      | (?P<name>[A-Za-z_$][\w$]*)
      | (?P<text>"(?:[^"\\\n]|\\.)*"|'(?:[^'\\\n]|\\.)*'|`(?:[^`\\]|\\.)*`)
      | (?P<symbol>[{}\[\](),:.;+\-*/])""",
    re.VERBOSE | re.DOTALL,
)


class Token(NamedTuple):
    kind: str  # number, name, text, symbol or end
    text: str
    end: int


class Tokens:
    """Moves through a query one token at a time. Spaces and comments between
    tokens are skipped."""

    def __init__(self, query: str) -> None:
        self._query = query
        self._position = 0

    def next_token(self) -> Token:
        """The next one, without moving past it."""
        while self._position < len(self._query):
            match = TOKEN.match(self._query, self._position)
            if match is None:
                raise self.error("Unexpected character")
            if match.lastgroup != "space":
                return Token(str(match.lastgroup), match.group(), match.end())
            self._position = match.end()
        return Token("end", "", self._position)

    def move_past(self, token: Token) -> None:
        self._position = token.end

    def take_match(self, pattern: re.Pattern[str]) -> re.Match[str] | None:
        """Moves past the pattern if it comes next."""
        match = pattern.match(self._query, self._position)
        if match is not None:
            self._position = match.end()
        return match

    def at_end(self) -> bool:
        return self.next_token().kind == "end"

    def peek(self, symbol: str) -> bool:
        token = self.next_token()
        return token.kind == "symbol" and token.text == symbol

    def accept(self, symbol: str) -> bool:
        """Moves past the symbol if it comes next."""
        if not self.peek(symbol):
            return False
        self.move_past(self.next_token())
        return True

    def expect(self, symbol: str) -> None:
        if not self.accept(symbol):
            raise self.error(f"Expected '{symbol}'")

    def name(self) -> str:
        token = self.next_token()
        if token.kind != "name":
            raise self.error("Expected a name")
        self.move_past(token)
        return token.text

    def error(self, message: str) -> ShellError:
        end = self._position + SHOWN_IN_ERRORS
        rest_of_line = self._query[self._position : end].split("\n")[0]
        where = f" at '{rest_of_line}'" if rest_of_line else " at the end"
        return ShellError(f"{message}{where}.")
