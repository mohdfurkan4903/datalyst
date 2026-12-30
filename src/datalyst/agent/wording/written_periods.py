"""Months, quarters and weeks in the ways that queries write them, such as Dec 2026."""

import re
from datetime import date
from typing import Any

_MONTHS = {f"{date(2000, month, 1):%b}".lower(): month for month in range(1, 13)}
_FULL_NAMES = [f"{date(2000, month, 1):%B}".lower() for month in range(1, 13)]
_NAMED_MONTH = re.compile(r"([a-z]+)[ -]+(\d{4})", re.IGNORECASE)
_YEAR_FIRST = re.compile(r"((?:19|20)\d{2})[-/](\d{1,2})")
_YEAR_LAST = re.compile(r"(\d{1,2})[-/]((?:19|20)\d{2})")
_QUARTER_FIRST = re.compile(r"Q([1-4])[ /-]((?:19|20)\d{2})", re.IGNORECASE)
_QUARTER_LAST = re.compile(r"((?:19|20)\d{2})[ /-]?Q([1-4])", re.IGNORECASE)
_WEEK = re.compile(r"((?:19|20)\d{2})[ /-]?W(\d{1,2})", re.IGNORECASE)
# "12-2026" can also be the number of an invoice.
_NAMES_OF_TIMES = {"month", "period", "date", "time", "quarter", "week"}


def as_iso(values: list[Any], words: set[str]) -> list[Any] | None:
    """The periods as 2026-12, 2026-Q4 or 2026-W09, if all values are periods. ``words``
    are those of the column's name."""
    is_named_so = bool(words & _NAMES_OF_TIMES)
    periods = [
        None if value is None else _period(str(value).strip(), is_named_so)
        for value in values
    ]
    all_are_periods = all(
        period is not None or value is None for period, value in zip(periods, values)
    )
    return periods if all_are_periods and any(periods) else None


def _period(text: str, is_named_so: bool) -> str | None:
    if named := _NAMED_MONTH.fullmatch(text):
        month = _number_of_month(named[1].lower())
        return f"{named[2]}-{month:02}" if month else None
    if quarter := _QUARTER_FIRST.fullmatch(text):
        return f"{quarter[2]}-Q{quarter[1]}"
    if quarter := _QUARTER_LAST.fullmatch(text):
        return f"{quarter[1]}-Q{quarter[2]}"
    if week := _WEEK.fullmatch(text):
        return f"{week[1]}-W{int(week[2]):02}"
    if not is_named_so:
        return None
    if found := _YEAR_FIRST.fullmatch(text):
        year, month = found[1], int(found[2])
    elif found := _YEAR_LAST.fullmatch(text):
        year, month = found[2], int(found[1])
    else:
        return None
    return f"{year}-{month:02}" if 1 <= month <= 12 else None


def _number_of_month(name: str) -> int | None:
    is_whole_name = name in _FULL_NAMES
    if is_whole_name or name in _MONTHS or name == "sept":
        return _MONTHS[name[:3]]
    return None
