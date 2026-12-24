"""On a poor scan a comma looks like a dot, or a dot gets lost."""

import re
from collections import Counter
from dataclasses import dataclass

from datalyst.pdf import currency
from datalyst.pdf.drafts.open_table import Rows
from datalyst.pdf.quoting import quoted

FEWEST_CLEAR_AMOUNTS = 3
FEWEST_VALUES = 5
USUAL_SHARE = 0.7
MOST_SHOWN = 8


def _amount_with(digits: str) -> re.Pattern[str]:
    """Three groups: what is before the digits, the digits, and what is after them."""
    symbol = rf"(?:{currency.SIGN_OR_CODE})?"
    return re.compile(rf"([-+(]?\s*{symbol}\s*[-+]?)({digits})(\s*{symbol}\s*\)?)")


@dataclass(frozen=True)
class _Style:
    thousands: str
    decimal: str
    pattern: re.Pattern[str]


_STYLES = (
    _Style(
        thousands=",", decimal=".", pattern=_amount_with(r"\d{1,3}(?:,\d{3})+\.\d{2}")
    ),
    _Style(
        thousands=".", decimal=",", pattern=_amount_with(r"\d{1,3}(?:\.\d{3})+,\d{2}")
    ),
)
_ANY_SEPARATORS = _amount_with(r"[1-9]\d{0,2}(?:[.,]\d{3})+[.,]\d{2}")
# WARNING: a dash is only a misread separator inside brackets. 100-250.00 is a range.
_IN_BRACKETS = re.compile(r"(\()([1-9]\d{0,2}(?:[.,-]\d{3})+[.,]\d{2})(\))")


def repair_separators(rows: Rows, column: int, name: str) -> list[str]:
    """Reads 91.653.20 as 91,653.20 in a column of such amounts. Returns doubts that name
    each change, and the values that only a person can put right."""
    return [
        *_repair_misread_separators(rows, column, name),
        *_lost_decimal_points(rows, column, name),
        *_unclear_dots(rows, column, name),
    ]


def _repair_misread_separators(rows: Rows, column: int, name: str) -> list[str]:
    style = _style_of([row[column] for row in rows])
    if style is None:
        return []
    changes = []
    for row in rows:
        text = row[column]
        match = _ANY_SEPARATORS.fullmatch(text) or _IN_BRACKETS.fullmatch(text)
        if not match or style.pattern.fullmatch(text) or _is_ip_address(match[2]):
            continue
        before, digits, after = match.groups()
        whole = re.sub(r"[.,-]", style.thousands, digits[:-3])
        repaired = f"{whole}{style.decimal}{digits[-2:]}"
        row[column] = f"{before}{repaired}{after}"
        changes.append(f'"{digits}" as "{repaired}"')
    return [f"{name}: read {', '.join(changes)}, like the rest."] if changes else []


def _style_of(values: list[str]) -> _Style | None:
    """How the column writes its amounts, if it does so clearly and in one way."""
    counts = [
        sum(bool(style.pattern.fullmatch(value)) for value in values)
        for style in _STYLES
    ]
    if min(counts) > 0 or max(counts) < FEWEST_CLEAR_AMOUNTS:
        return None
    return _STYLES[counts.index(max(counts))]


def _is_ip_address(text: str) -> bool:
    parts = text.split(".")
    return len(parts) == 4 and all(part.isdigit() and int(part) < 256 for part in parts)


def _lost_decimal_points(rows: Rows, column: int, name: str) -> list[str]:
    values = [row[column] for row in rows if re.search(r"\d", row[column])]
    decimals_of_values = [_decimals(value) for value in values]
    usual = _usual_decimals([n for n in decimals_of_values if n is not None])
    if usual is None or len(values) < FEWEST_VALUES:
        return []
    if decimals_of_values.count(usual) < USUAL_SHARE * len(values):
        return []
    are_thousands = usual == 3 and not any(
        re.search(r"\.\d{3}\D*$", value) for value in values
    )
    suspects = [
        value
        for value, decimals in zip(values, decimals_of_values, strict=True)
        if decimals is None and len(re.sub(r"\D", "", value)) > usual
    ]
    if not suspects or are_thousands:
        return []
    shown = quoted(suspects, MOST_SHOWN)
    return [f"{name}: {shown} may have lost the decimal point. Correct them."]


def _decimals(value: str) -> int | None:
    match = re.search(r"[.,](\d+)\D*$", value)
    return len(match[1]) if match else None


def _usual_decimals(decimals: list[int]) -> int | None:
    return Counter(decimals).most_common(1)[0][0] if decimals else None


def _unclear_dots(rows: Rows, column: int, name: str) -> list[str]:
    """1.250 may have been 1,250 on the page, unless every value has three decimals."""
    values = [row[column] for row in rows if row[column]]
    unclear = [
        value
        for value in values
        if re.search(r"\d\.\d{3}$", value.strip(f"{currency.SIGNS}%() "))
    ]
    is_usual_style = len(unclear) == len(values) and len(values) > 3
    if not unclear or is_usual_style:
        return []
    return [
        f'{name}: "{unclear[0]}" has a dot where a comma may belong. Check the column.'
    ]
