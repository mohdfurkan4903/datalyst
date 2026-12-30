"""What the columns of a result hold: amounts, points in time, or names."""

import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from datalyst.agent.wording.distinct_counts import counts_different_things
from datalyst.agent.wording.written_periods import as_iso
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
_PARTS_OF_TIME = {"year", "quarter", "month", "week", "day", "weekday", "hour"}
# "last_year" can hold the sales of last year, and "order_month" is a month.
_AMOUNT_WORDS = {
    *("per", "by", "in", "a", "each", "every", "last", "this", "next", "previous"),
    *("prev", "current", "past", "avg", "average", "total", "count"),
}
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
    counts_different: bool = False  # such as the customers of each month

    @property
    def is_percentage(self) -> bool:
        words = words_of(self.name)
        if words & {"percent", "percentage", "pct"}:
            return True
        # A share of one. Others, such as an hourly rate, are amounts.
        return bool(words & {"rate", "ratio", "share"}) and all(
            0 <= value <= 1 for value in self.values if value is not None
        )

    @property
    def can_be_added_up(self) -> bool:
        means_nothing = self.counts_different or words_of(self.name) & _NOT_ADDED_UP
        return self.is_amount and not means_nothing


def columns_of(result: QueryResult, query: str) -> list[ResultColumn]:
    rows = result.model_dump(mode="json")["rows"]
    columns = [
        _column(name, [row[index] for row in rows], query)
        for index, name in enumerate(result.columns)
    ]
    return _with_months_of_a_year(columns)


def _with_months_of_a_year(columns: list[ResultColumn]) -> list[ResultColumn]:
    """A year and the number of a month, in two columns, are one point in time."""
    years = [each for each in columns if each.is_time and _are_years(each.values)]
    months = [
        each
        for each in columns
        if _last_word(each.name) == "month" and _are_months(each.values)
    ]
    if len(years) != 1 or len(months) != 1:
        return columns
    [year], [month] = years, months
    moments = [f"{y}-{m:02}" for y, m in zip(year.values, month.values, strict=True)]
    together = ResultColumn(month.name, moments, is_amount=False, is_time=True)
    return [together, *(each for each in columns if each not in (year, month))]


def _are_years(values: Sequence[Any]) -> bool:
    return all(_YEAR.fullmatch(str(value)) for value in values)


def _are_months(values: Sequence[Any]) -> bool:
    return all(type(value) is int and 1 <= value <= 12 for value in values)


def _column(name: str, values: list[Any], query: str) -> ResultColumn:
    words = words_of(name)
    values = as_iso(values, words) or values
    known = [value for value in values if value is not None]
    is_time = bool(known) and all(_is_moment(value, words) for value in known)
    numbers = [_as_number(value) for value in values]
    is_amount = (
        bool(known)
        and not is_time
        and _last_word(name) not in _NAMES_SOMETHING
        and not _is_part_of_time(name, known)
        and all(n is not None for n, v in zip(numbers, values) if v is not None)
    )
    return ResultColumn(
        name,
        numbers if is_amount else values,
        is_amount,
        is_time,
        counts_different_things(name, query),
    )


def _is_part_of_time(name: str, values: list[Any]) -> bool:
    if name.strip().lower() in _PARTS_OF_TIME:
        return True
    could_be = all(type(value) is int and 0 <= value <= 53 for value in values)
    is_named_so = _last_word(name) in _PARTS_OF_TIME
    return could_be and is_named_so and not words_of(name) & _AMOUNT_WORDS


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


def words_of(name: str) -> set[str]:
    spaced = re.sub(r"([a-z])([A-Z])", r"\1 \2", name)
    return set(re.split(r"[\W_]+", spaced.lower()))


def _last_word(name: str) -> str:
    return re.split(r"[\W_]+", name.lower().strip("_ "))[-1]
