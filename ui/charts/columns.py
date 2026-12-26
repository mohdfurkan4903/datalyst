"""What the columns of a result hold: amounts, points in time, or numbers that
only name something."""

import re
from typing import Any

import pandas as pd

from ui.result_data import NOT_FINITE

_DATE_LIKE = re.compile(r"^(\d{4}-\d{2}(-\d{2})?([ T].*)?|\d{4}-W\d{2}|\d{4}-Q[1-4])$")
_YEAR = re.compile(r"^(19|20)\d{2}$")
# Only digits: 202401 can be January 2024, or an amount or a code.
_MONTH_DIGITS = r"^((?:19|20)\d{2})(0[1-9]|1[0-2])"
_DAY_DIGITS = r"(0[1-9]|[12]\d|3[01])"
_MONTH_OR_DAY = re.compile(f"{_MONTH_DIGITS}{_DAY_DIGITS}?$")
_DAY = re.compile(f"{_MONTH_DIGITS}{_DAY_DIGITS}$")

_TIME_WORDS = ("year", "month", "date", "day", "week", "period", "quarter")
_PARTS_OF_TIME = {
    "quarter": (1, 4),
    "month": (1, 12),
    "week": (0, 53),
    "day": (0, 31),
    "weekday": (0, 7),
    "dow": (0, 7),
    "hour": (0, 23),
}
_PART_ENDINGS = re.compile(r"_(num|number|of_(year|quarter|month|week|day))$")
# orders_per_month and sales_last_month are amounts, and order_month is a month.
_AMOUNT_WORDS = {
    *("per", "by", "in", "a", "each", "every", "last", "this", "next", "previous"),
    *("prev", "current", "past", "avg", "average", "total", "count"),
}
_CODES = (
    "phone",
    "telephone",
    "mobile",
    "fax",
    "zip",
    "zipcode",
    "postcode",
    "pincode",
    "barcode",
    "sku",
)
_PLACE_ON_MAP = ("lat", "lng", "lon", "long", "latitude", "longitude")


def column_values(columns: list[str], rows: list[list[Any]], name: str) -> list[Any]:
    index = columns.index(name)
    return [row[index] for row in rows]


def numeric_columns(columns: list[str], rows: list[list[Any]]) -> list[str]:
    return [
        name
        for index, name in enumerate(columns)
        if _all_numbers([row[index] for row in rows])
    ]


def _all_numbers(values: list[Any]) -> bool:
    known = [v for v in values if v is not None and v not in NOT_FINITE]
    return bool(known) and all(_is_number(v) for v in known)


def _is_number(value: Any) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool)


def looks_temporal(name: str, values: list[Any]) -> bool:
    known = [v for v in values if v is not None]
    if not known:
        return False
    if any(word in name.lower() for word in _TIME_WORDS):
        patterns = (_DATE_LIKE, _MONTH_OR_DAY, _YEAR)
    elif any(_is_number(v) for v in known):
        return False
    else:
        patterns = (_DATE_LIKE, _DAY)
    return all(any(p.match(str(value)) for p in patterns) for value in known)


def is_part_of_time(name: str, values: list[Any]) -> bool:
    """Whether the numbers are months of a year, hours of a day and so on. Only by
    their usual names, or of something, as in order_month."""
    known = [v for v in values if v is not None]
    part = name.lower().rsplit(".", 1)[-1].strip().replace(" ", "_")
    part = _PART_ENDINGS.sub("", part)
    *before, last_word = part.split("_")
    if not _AMOUNT_WORDS.intersection(before):
        part = last_word
    if part not in _PARTS_OF_TIME or not known:
        return False
    first, last = _PARTS_OF_TIME[part]
    return all(_is_number(v) and v % 1 == 0 and first <= v <= last for v in known)


def moment(value: Any) -> str | None:
    """A point in time as a chart's axis reads it: 202401 is 2024-01, not a
    number between 202400 and 202500."""
    if pd.isna(value):
        return None
    if isinstance(value, float) and value.is_integer():
        value = int(value)  # a column of whole numbers with a gap
    text = str(value)
    if digits := _MONTH_OR_DAY.match(text):
        return "-".join(part for part in digits.groups() if part)
    return text


def is_identifier(name: str) -> bool:
    """Whether adding up or comparing the numbers would mean nothing, as for an id,
    a phone number or a place on a map."""
    # The last part of a nested name such as address.geo.lat.
    last_part = name.lower().rsplit(".", 1)[-1].strip().replace(" ", "_")
    last_word = last_part.removesuffix("_number").rsplit("_", 1)[-1]
    return (
        last_part == "id"
        or last_part in _PLACE_ON_MAP
        or last_word in _CODES
        or last_part.endswith(("_id", "_no", "_cd", "_code"))
    )
