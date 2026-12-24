import re

from datalyst.pdf.currency import SIGN_OR_CODE
from datalyst.pdf.drafts.open_table import Rows

SYMBOL_SHARE = 0.6
_BEFORE_NUMBER = re.compile(rf"\(?\s*({SIGN_OR_CODE})\s*\(?|\(")
_AFTER_NUMBER = re.compile(r"\)?\s*%?\s*\)?")


def rejoin_detached_symbols(rows: Rows) -> None:
    """Reports often set the currency, a closing bracket or % in a column of its own.
    Moves them back to their number, which leaves that column empty."""
    width = len(rows[0])
    for column in range(width):
        values = [row[column] for row in rows if row[column]]
        if column + 1 < width and _are_mostly(values, _BEFORE_NUMBER):
            _move_to_the_right(rows, column)
        if column > 0 and _are_mostly(values, _AFTER_NUMBER):
            _move_to_the_left(rows, column)


def _are_mostly(values: list[str], symbol: re.Pattern[str]) -> bool:
    symbols = sum(bool(symbol.fullmatch(value)) for value in values)
    return bool(values) and symbols >= SYMBOL_SHARE * len(values)


def _move_to_the_right(rows: Rows, column: int) -> None:
    for row in rows:
        symbol, number = row[column], row[column + 1]
        if number and _BEFORE_NUMBER.fullmatch(symbol):
            row[column : column + 2] = ["", f"{symbol}{number}"]


def _move_to_the_left(rows: Rows, column: int) -> None:
    for row in rows:
        number, symbol = row[column - 1], row[column]
        if number and symbol and _AFTER_NUMBER.fullmatch(symbol):
            row[column - 1 : column + 1] = [f"{number}{symbol}", ""]
