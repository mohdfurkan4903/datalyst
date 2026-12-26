import math
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID

MOST_DECIMALS_OF_AN_AMOUNT = 4


def json_cell(value: Any) -> Any:
    if isinstance(value, Decimal):
        value = _number(value)
    if isinstance(value, float) and not math.isfinite(value):
        # JSON has no such numbers. Left out, they'd look like missing values.
        return "NaN" if math.isnan(value) else f"{'-' if value < 0 else ''}Infinity"
    if isinstance(value, float) and value.is_integer() and abs(value) < 2**53:
        return int(value)  # a year is 2025, not 2025.0, whatever computed it
    if isinstance(value, datetime | date | time):
        return value.isoformat()
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, bytes | memoryview):
        return bytes(value).hex()
    if isinstance(value, timedelta):
        return _duration(value)
    if isinstance(value, dict):
        return {str(key): json_cell(item) for key, item in value.items()}
    if isinstance(value, list | tuple | set | frozenset):
        return [json_cell(item) for item in value]
    if value is None or isinstance(value, str | int | float):
        return value
    # Types only one database has, such as Postgres ranges: as they are shown.
    return str(value)


def _number(value: Decimal) -> float | int | str:
    """As a float, unless that would change the number: then a whole number stays
    whole, and any other is sent as text."""
    near = float(value)
    if not value.is_finite() or _is_shown_as(near, value):
        return near
    return int(value) if value == value.to_integral_value() else format(value, "f")


def _is_shown_as(near: float, value: Decimal) -> bool:
    shown = Decimal(repr(near))
    if shown == value:
        return True
    # With this many decimals it comes from dividing, and is rounded already.
    is_rounded_already = -value.as_tuple().exponent > MOST_DECIMALS_OF_AN_AMOUNT
    return is_rounded_already and abs(value) < 2**53


def _duration(value: timedelta) -> str:
    """3 days 2:00:00, or 12:30:00 (also how MySQL's driver gives a time of day)."""
    past = abs(value)
    clock = str(past - timedelta(days=past.days))
    days = f"{past.days} day{'' if past.days == 1 else 's'} " if past.days else ""
    return f"{'-' if value < timedelta(0) else ''}{days}{clock}"
