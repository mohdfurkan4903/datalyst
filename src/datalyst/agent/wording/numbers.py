"""How numbers are written for the model, and whether those it writes are in the data."""

import math
import re
from collections.abc import Iterable

_NUMBER = re.compile(
    r"(?<![\w.,])(?P<digits>\d[\d,]*(?:\.\d+)?)"
    r"(?:\s?(?P<scale>thousand|million|billion|trillion|lakh|crore|bn|[kmb])\b)?"
    r"(?P<percent>\s?(?:%|percent\b))?",
    re.IGNORECASE,
)
_DATE = re.compile(r"\d{4}-\d{2}(?:-\d{2})?(?:[T ]\d{2}:[\d:.]+)?")
_INSIDE_TEXT = re.compile(r"\d+(?:\.\d+)?")
_SCALES = {
    "thousand": 1e3,
    "k": 1e3,
    "lakh": 1e5,
    "million": 1e6,
    "m": 1e6,
    "crore": 1e7,
    "billion": 1e9,
    "bn": 1e9,
    "b": 1e9,
    "trillion": 1e12,
}
# "The top 3" counts rows, and is in no row.
MOST_TO_COUNT = 10


def shown(value: float) -> str:
    """1,234.5 for 1234.5, and enough decimals for small values."""
    if not math.isfinite(value):
        return str(value)
    decimals = 2
    if 0 < abs(value) < 0.1:
        decimals = 1 - math.floor(math.log10(abs(value)))
    text = f"{value:,.{decimals}f}"
    return text.rstrip("0").rstrip(".") if "." in text else text


def shown_percent(share: float) -> str:
    return f"{shown(round(share * 100, 1))}%"


def change(before: float, after: float, *, of_percentages: bool = False) -> str:
    """Such as "from 80 to 100, up by 20 (25%)"."""
    span = f"from {shown(before)} to {shown(after)}"
    if before == after:
        return f"{span}, no change"
    way = "up" if after > before else "down"
    by = difference(after, before, of_percentages=of_percentages)
    return f"{span}, {way} by {by}"


def difference(value: float, base: float, *, of_percentages: bool = False) -> str:
    """Such as "20 (25%)" from 80 to 100. From 10% to 15% is "5 percentage points":
    "50%" would be taken for those."""
    amount = shown(abs(value - base))
    if of_percentages:
        is_share_of_one = max(abs(value), abs(base)) <= 1
        return amount if is_share_of_one else f"{amount} percentage points"
    # No percentage of nothing, or of a loss.
    if base <= 0 or value < 0:
        return amount
    return f"{amount} ({shown_percent(abs(value - base) / base)})"


def numbers_not_in(text: str, sources: Iterable[str], row_count: int) -> list[str]:
    """The numbers of a text that are in none of its sources, as they are written."""
    known: set[float] = set(range(min(row_count, MOST_TO_COUNT) + 1))
    # "Up by 5%" is no count of rows, and "12%" is no month.
    for_percentages: set[float] = set()
    for source in sources:
        known |= _known_numbers(source)
        for_percentages |= _known_numbers(_DATE.sub(" ", source))
    return [
        match[0].strip()
        for match in _NUMBER.finditer(text)
        if not _is_known(match, for_percentages if match["percent"] else known)
    ]


def _known_numbers(source: str) -> set[float]:
    numbers = {_value(match) for match in _NUMBER.finditer(source)}
    # The parts of dates, codes and names: 2025-03-14, ORD-1009, 10:30.
    numbers |= {float(digits) for digits in _INSIDE_TEXT.findall(source)}
    parts = {float(digits) for digits in re.findall(r"\d+", source)}
    return numbers | parts


def _is_known(match: re.Match, known: set[float]) -> bool:
    """Rounding is fine: 1.2 million is 1,234,567, and 12% is 12.3%."""
    value, half_a_step = _value(match), _step(match) / 2 * 1.0001
    if any(abs(abs(number) - value) <= half_a_step for number in known):
        return True
    # A share of 0.123 is 12.3%.
    return bool(match["percent"]) and any(
        abs(abs(number) * 100 - value) <= half_a_step
        for number in known
        if abs(number) <= 1 and not float(number).is_integer()
    )


def _value(match: re.Match) -> float:
    return float(match["digits"].replace(",", "")) * _scale(match)


def _step(match: re.Match) -> float:
    """The value of the last digit that is written."""
    _, _, decimals = match["digits"].partition(".")
    return 10 ** -len(decimals) * _scale(match)


def _scale(match: re.Match) -> float:
    return _SCALES[match["scale"].lower()] if match["scale"] else 1.0
