"""Which of the periods of a result isn't over yet."""

import re
from datetime import date
from itertools import pairwise

_PARTS = re.compile(r"(\d{4})-?(\d{2})(?:-(\d{2}))?")


# "The last 12 months" start today a year ago, in the middle of a month.
_STARTS_ANY_DAY = re.compile(
    r"\b(now|current_date|current_timestamp|curdate|getdate|sysdate|systimestamp|today"
    r"|sysdatetime|getutcdate|localtimestamp|interval|dateadd|date_sub|add_months"
    r"|new\s+Date)\b|\$\$NOW|'\d{4}-\d{2}-(?!01)\d{2}",
    re.IGNORECASE,
)


def may_start_late(query: str) -> bool:
    """Whether the query can have cut off the start of the first period."""
    return bool(_STARTS_ANY_DAY.search(query))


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
    year, month, day = parts[-1].groups()
    days = {part[3] for part in parts}
    if days <= {None, "01"}:
        length = _months_between(parts)
        months_left = (today.year - int(year)) * 12 + today.month - int(month)
        return months_left < length
    return f"{year}-{month}-{day}" >= today.isoformat()


def _months_between(parts: list[re.Match]) -> int:
    """1 for months, 3 for quarters and 12 for years written as their first day."""
    numbers = [int(part[1]) * 12 + int(part[2]) for part in parts]
    steps = [after - before for before, after in pairwise(numbers)]
    smallest = min((step for step in steps if step > 0), default=1)
    only_quarters = all((number - 1) % 3 == 0 for number in numbers)
    only_years = all((number - 1) % 12 == 0 for number in numbers)
    if only_years and smallest >= 12:
        return 12
    return 3 if only_quarters and smallest >= 3 else 1
