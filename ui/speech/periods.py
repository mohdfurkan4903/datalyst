"""Which of the points in time of a chart isn't over yet: December, on 12 December."""

import re
from datetime import date, timedelta
from itertools import pairwise
from typing import Any

_YEAR = re.compile(r"\d{4}")
_WEEK_OR_QUARTER = re.compile(r"(\d{4})-([WQ])(\d{1,2})")
_DAY = re.compile(r"(\d{4})-?(\d{2})(?:-?(\d{2})([T ]00:00\D.*)?)?")


def are_months(times: list[Any]) -> bool:
    """Months are often written as their first day."""
    days = [_as_day(time) for time in times]
    is_written_out = all("-" in str(time) for time in times)
    return is_written_out and all(day is not None and day.day == 1 for day in days)


def is_last_running(times: list[Any], today: date) -> bool:
    """Whether the last of these times, which are in order, goes on after today."""
    last = str(times[-1])
    if _YEAR.fullmatch(last):
        return int(last) >= today.year
    if part := _WEEK_OR_QUARTER.fullmatch(last):
        year, week, _ = today.isocalendar()
        now = (year, week) if part[2] == "W" else (today.year, (today.month + 2) // 3)
        return (int(part[1]), int(part[3])) >= now
    days = [_as_day(time) for time in times]
    if None in days:
        return False
    if all(day.day == 1 for day in days):
        months = [day.year * 12 + day.month for day in days]
        return months[-1] + _shortest_step(months) > today.year * 12 + today.month
    length = 7 if _are_weeks(days) else 1
    return days[-1] + timedelta(days=length) > today


def _are_weeks(days: list[date]) -> bool:
    """Weeks written as their first day."""
    steps = [(after - before).days for before, after in pairwise(days)]
    return bool(steps) and all(step and step % 7 == 0 for step in steps)


def _shortest_step(numbers: list[int]) -> int:
    """How many months one period has."""
    steps = [after - before for before, after in pairwise(numbers)]
    return min((step for step in steps if step > 0), default=1)


def _as_day(time: Any) -> date | None:
    parts = _DAY.fullmatch(str(time))
    if parts is None:
        return None
    try:
        return date(int(parts[1]), int(parts[2]), int(parts[3] or 1))
    except ValueError:
        return None
