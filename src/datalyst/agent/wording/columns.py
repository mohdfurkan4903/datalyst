"""What the columns of a result hold: amounts, points in time, or names."""

import re
from dataclasses import dataclass
from typing import Any

from datalyst.core.models import QueryResult

_DECIMAL = re.compile(r"-?\d+\.\d+")
_MOMENT = re.compile(r"\d{4}-\d{2}(-\d{2})?([ T].*)?|\d{4}-(W\d{2}|Q[1-4])")
_YEAR = re.compile(r"(19|20)\d{2}")
_COMPACT_MONTH = re.compile(r"(19|20)\d{2}(0[1-9]|1[0-2])")
_NAMES_SOMETHING = {
    *("id", "code", "cd", "no", "number", "phone", "mobile", "zip", "zipcode"),
    *("postcode", "pincode", "sku", "barcode", "lat", "lon", "lng", "latitude"),
    "longitude",
}
# Only as the whole name: "last_year" can hold the sales of last year.
_PARTS_OF_TIME = {"year", "quarter", "month", "week", "day", "weekday", "hour"}
# Adding these up means nothing.
_NOT_ADDED_UP = {
    *("avg", "average", "mean", "median", "min", "max", "lowest", "highest", "rate"),
    *("ratio", "share", "percent", "percentage", "pct", "price", "rank", "age"),
    *("per", "distinct", "unique", "cumulative", "running", "score", "rating"),
    *("balance", "stock", "growth", "change", "margin"),
}


@dataclass(frozen=True)
class ResultColumn:
    name: str
    values: list[Any]  # as in JSON, but exact decimals are numbers
    is_amount: bool
    is_time: bool

    @property
    def can_be_added_up(self) -> bool:
        return self.is_amount and not _words(self.name) & _NOT_ADDED_UP


def columns_of(result: QueryResult) -> list[ResultColumn]:
    rows = result.model_dump(mode="json")["rows"]
    return [
        _column(name, [row[index] for row in rows])
        for index, name in enumerate(result.columns)
    ]


def _column(name: str, values: list[Any]) -> ResultColumn:
    known = [value for value in values if value is not None]
    words = _words(name)
    is_time = bool(known) and all(_is_moment(value, words) for value in known)
    numbers = [_as_number(value) for value in values]
    is_amount = (
        bool(known)
        and not is_time
        and _last_word(name) not in _NAMES_SOMETHING
        and name.strip().lower() not in _PARTS_OF_TIME
        and all(n is not None for n, v in zip(numbers, values) if v is not None)
    )
    return ResultColumn(name, numbers if is_amount else values, is_amount, is_time)


def _is_moment(value: Any, words: set[str]) -> bool:
    text = str(value)
    if isinstance(value, str) and _MOMENT.fullmatch(text):
        return True
    if "year" in words and _YEAR.fullmatch(text):
        return True
    is_month = bool(words & {"month", "period"})
    return is_month and bool(_COMPACT_MONTH.fullmatch(text))


def _as_number(value: Any) -> int | float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int | float):
        return value
    if isinstance(value, str) and _DECIMAL.fullmatch(value):
        return float(value)
    return None


def _words(name: str) -> set[str]:
    spaced = re.sub(r"([a-z])([A-Z])", r"\1 \2", name)
    return set(re.split(r"[\W_]+", spaced.lower()))


def _last_word(name: str) -> str:
    return re.split(r"[\W_]+", name.lower().strip("_ "))[-1]
