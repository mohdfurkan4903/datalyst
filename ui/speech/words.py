import math
import re
from datetime import date, datetime
from typing import Any

import numpy as np

MOST_WORDS = 60

_MIDNIGHT = re.compile(r"\d{4}-\d{2}-\d{2}(T00:00:00(\.0+)?(Z|\+00:00)?)?$")
_MOMENT = re.compile(r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}")
_MONTH = re.compile(r"(\d{4})-?(0[1-9]|1[0-2])$")
_WEEK_OR_QUARTER = re.compile(r"(\d{4})-([WQ])0?(\d{1,2})$")


def shorten(text: str) -> str:
    words = text.split()
    if len(words) <= MOST_WORDS:
        return " ".join(words)
    return " ".join(words[:MOST_WORDS]) + ", and more on the screen"


def say_name(column: str) -> str:
    return re.sub(r"[_\W]+", " ", column).strip().lower().capitalize() or "Result"


def say_value(value: Any) -> str:
    if isinstance(value, np.generic):  # a table's number is no int to Python
        value = value.item()
    if value is None:
        return "nothing"
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, float):
        return _say_decimal(value)
    if isinstance(value, int):
        could_be_a_year = 1900 <= value <= 2100
        return str(value) if could_be_a_year else f"{value:,}"
    if isinstance(value, list | dict):
        return f"{len(value)} items"
    return _say_text(str(value).strip())


def _say_decimal(value: float) -> str:
    if not math.isfinite(value):
        return str(value)
    decimals = 2
    if 0 < abs(value) < 0.1:  # 0.0042 is not 0
        decimals = 1 - math.floor(math.log10(abs(value)))
    text = f"{value:,.{decimals}f}"
    return text.rstrip("0").rstrip(".")


def _say_text(text: str) -> str:
    try:
        if _MIDNIGHT.match(text):
            return _say_day(date.fromisoformat(text[:10]))
        if _MOMENT.match(text):
            moment = datetime.fromisoformat(text)
            return f"{_say_day(moment)} at {moment:%H:%M}"
        if re.fullmatch(r"-?\d+\.\d+", text):  # exact decimals arrive as text
            return say_value(float(text))
    except ValueError:
        pass
    return text or "nothing"


def _say_day(day: date) -> str:
    return f"{day.day} {day:%B %Y}"


def say_time(value: Any) -> str:
    """A point in time as people say it: "2025-03" and "202503" are March 2025."""
    text = str(value).strip()
    if month := _MONTH.match(text):
        return f"{date(int(month[1]), int(month[2]), 1):%B %Y}"
    if part := _WEEK_OR_QUARTER.match(text):
        kind = "week" if part[2] == "W" else "quarter"
        return f"{kind} {part[3]} of {part[1]}"
    if re.fullmatch(r"\d{8}", text):
        text = f"{text[:4]}-{text[4:6]}-{text[6:]}"
    return say_value(text)
