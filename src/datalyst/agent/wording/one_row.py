"""Compares the amounts of a single row, such as this_month and last_month."""

import re
from collections.abc import Iterator
from itertools import combinations
from typing import NamedTuple

from datalyst.agent.wording.columns import ResultColumn, words_of
from datalyst.agent.wording.numbers import change, difference, shown

# The last 30 days come after the previous 30, and before this month.
_ORDER = {"previous": 0, "prev": 0, "prior": 0, "last": 1, "this": 2, "current": 2}
_RUNNING = {"this", "current"}
_PERIODS = {"day", "week", "month", "quarter", "year"}
_YEAR = re.compile(r"(19|20)\d{2}")


class _Amount(NamedTuple):
    name: str
    value: float
    when: int | None  # to put amounts in order; None: the name says no time
    about: frozenset[str]  # its other words
    is_running: bool
    is_percentage: bool


def about_one_row(amounts: list[ResultColumn]) -> Iterator[str]:
    known = [_amount(each) for each in amounts if each.values[0] is not None]
    for pair in combinations(known, 2):
        first, second = pair
        if first.is_percentage != second.is_percentage:
            continue
        if first.when is None or second.when is None:
            yield _difference(first, second)
        elif first.about == second.about and first.when != second.when:
            yield _development(*sorted(pair, key=lambda each: each.when))


def _amount(column: ResultColumn) -> _Amount:
    words = words_of(column.name)
    times = {word: _ORDER[word] for word in words & _ORDER.keys()}
    times |= {word: int(word) for word in words if _YEAR.fullmatch(word)}
    return _Amount(
        name=column.name,
        value=column.values[0],
        when=max(times.values(), default=None),
        about=frozenset(words - times.keys()),
        is_running=bool(words & _RUNNING and words & _PERIODS),
        is_percentage=column.is_percentage,
    )


def _difference(first: _Amount, second: _Amount) -> str:
    lower, higher = sorted((first, second), key=lambda each: each.value)
    if lower.value == higher.value:
        return f"{first.name} and {second.name} are the same: {shown(first.value)}."
    more = difference(higher.value, lower.value, of_percentages=first.is_percentage)
    return f"{higher.name} is higher than {lower.name} by {more}."


def _development(before: _Amount, after: _Amount) -> str:
    changed = change(before.value, after.value, of_percentages=before.is_percentage)
    said = f"From {before.name} to {after.name}: {changed}"
    return (
        f"{said}, but {after.name} isn't over yet." if after.is_running else f"{said}."
    )
