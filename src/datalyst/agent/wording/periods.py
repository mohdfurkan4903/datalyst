"""Which of the periods of a result isn't over yet."""

import re
from datetime import date, timedelta
from itertools import pairwise

from datalyst.agent.wording.calls import end_of_call

_PARTS = re.compile(r"(\d{4})-?(\d{2})(?:-(\d{2}))?")

# "The last 12 months" start today a year ago, in the middle of a month.
_STARTS_ANY_DAY = re.compile(
    r"\b(now|current_date|current_timestamp|curdate|getdate|sysdate|systimestamp|today"
    r"|sysdatetime|getutcdate|localtimestamp|interval|dateadd|date_sub|add_months"
    r"|new\s+Date)\b|\$\$NOW|'\d{4}-\d{2}-(?!01)\d{2}",
    re.IGNORECASE,
)


# "The start of this month", also some months earlier.
_START_OF_MONTH = re.compile(
    r"\bdate_?trunc\s*\(\s*'?(month|quarter|year)\b'?\s*,"
    r"|\btoStartOf(Month|Quarter|Year)\s*\(",
    re.IGNORECASE,
)
_MONTHS_EARLIER = re.compile(
    r"\s*[-+]\s*interval\s+'?\d+'?\s*(mon|month|quarter|year)s?\b'?", re.IGNORECASE
)


def may_start_late(query: str, moments: list[str]) -> bool:
    """Whether the query can have cut off the start of the first period."""
    if _are_months(moments):
        query = _without_starts_of_months(query)
    return bool(_STARTS_ANY_DAY.search(query))


def _without_starts_of_months(query: str) -> str:
    kept, place = [], 0
    while start := _START_OF_MONTH.search(query, place):
        kept.append(query[place : start.start()])
        place = end_of_call(query, query.index("(", start.start()))
        if earlier := _MONTHS_EARLIER.match(query, place):
            place = earlier.end()
    return "".join([*kept, query[place:]])


def _are_months(moments: list[str]) -> bool:
    parts = [_PARTS.fullmatch(moment[: len("2026-12-01")]) for moment in moments]
    if not all(parts) or {part[3] for part in parts} - {None, "01"}:
        return False
    return _months_between(parts) == 1


def is_unfinished(moments: list[str], today: date) -> bool:
    """Whether today is part of the last of these moments, or before it. How long a
    period is, is seen from all of them: only first days of a month are months."""
    last = moments[-1]
    if re.fullmatch(r"\d{4}", last):
        return int(last) >= today.year
    if week := re.fullmatch(r"(\d{4})-W(\d{2})", last):
        year, number, _ = today.isocalendar()
        return (int(week[1]), int(week[2])) >= (year, number)
    if quarter := re.fullmatch(r"(\d{4})-Q([1-4])", last):
        this_quarter = (today.month + 2) // 3
        return (int(quarter[1]), int(quarter[2])) >= (today.year, this_quarter)
    parts = [_PARTS.match(moment) for moment in moments]
    if not all(parts):
        return False
    year, month, _ = parts[-1].groups()
    days = {part[3] for part in parts}
    if days <= {None, "01"}:
        length = _months_between(parts)
        months_left = (today.year - int(year)) * 12 + today.month - int(month)
        return months_left < length
    try:
        days_long = 7 if _are_weeks(parts) else 1
        return _as_date(parts[-1]) > today - timedelta(days=days_long)
    except ValueError:  # MySQL can hold 0000-00-00
        return False


def _are_weeks(parts: list[re.Match]) -> bool:
    """Weeks written as their first day are always 7 days, or 14 and more, apart."""
    steps = [_as_date(after) - _as_date(before) for before, after in pairwise(parts)]
    return bool(steps) and all(step.days and step.days % 7 == 0 for step in steps)


def _as_date(parts: re.Match) -> date:
    return date(int(parts[1]), int(parts[2]), int(parts[3] or 1))


def _months_between(parts: list[re.Match]) -> int:
    """1 for months, and 3, 6 or 12 for longer periods written as their first day."""
    numbers = [int(part[1]) * 12 + int(part[2]) for part in parts]
    steps = [after - before for before, after in pairwise(numbers)]
    smallest = min((step for step in steps if step > 0), default=1)
    for length in (12, 6, 3):
        if smallest >= length and all((n - 1) % length == 0 for n in numbers):
            return length
    return 1
