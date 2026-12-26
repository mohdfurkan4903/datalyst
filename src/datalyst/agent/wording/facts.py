"""What people want to know about the rows of an answer, calculated here: language
models are bad at arithmetic."""

import re
from collections.abc import Iterator
from datetime import date
from itertools import combinations

from datalyst.agent.wording.amounts import (
    average_of,
    extremes,
    first_of_some,
    shares_of,
    total_of,
)
from datalyst.agent.wording.columns import ResultColumn, columns_of
from datalyst.agent.wording.numbers import shown, shown_percent
from datalyst.agent.wording.periods import is_unfinished, may_start_late
from datalyst.core.models import QueryResult

MOST_AMOUNTS = 4
LONGEST_LABEL = 80

# The query itself kept only some rows, as for "the top 5".
_KEEPS_SOME = re.compile(
    r"\b(limit|top|rownum|fetch\s+(first|next)|row_number|rank|dense_rank)\b",
    re.IGNORECASE,
)
_LAST_LIMIT = re.compile(r"\blimit\s+(\d+)\s*;?\s*$", re.IGNORECASE)


def facts_about(result: QueryResult, query: str, today: date) -> list[str]:
    columns = columns_of(result)
    amounts = [column for column in columns if column.is_amount][:MOST_AMOUNTS]
    if len(result.rows) == 1:
        return list(_about_one_row(amounts))
    if result.more_rows:
        # What is highest or first among some of the rows says nothing.
        found = shown(result.row_count)
        return [
            f"More than {found} rows were found, and it is not known how many.",
            "What is the highest, lowest or total of all of them is not known either.",
        ]
    names = [column for column in columns if not column.is_amount]
    is_all = _has_all_rows(result.row_count, query)
    facts = [_how_many(result.row_count, is_all)]
    for amount in amounts:
        facts += _about_amount(amount, names, is_all, query, today)
    return facts


def _has_all_rows(number: int, query: str) -> bool:
    last_limit = _LAST_LIMIT.search(query)
    if last_limit and number < int(last_limit[1]):
        query = query[: last_limit.start()]
    return not _KEEPS_SOME.search(query)


def _how_many(number: int, is_all: bool) -> str:
    if is_all:
        return f"{shown(number)} rows were found, and these are all of them."
    return (
        f"The query kept only these {shown(number)} rows. There can be more, so the "
        "total of all of them and the share of each are not known."
    )


def _about_one_row(amounts: list[ResultColumn]) -> Iterator[str]:
    for first, second in combinations(amounts, 2):
        before, after = first.values[0], second.values[0]
        if before is None or after is None:
            continue
        change = _change(before, after)
        yield f"From {first.name} to {second.name}: {change}."


def _about_amount(
    amount: ResultColumn,
    names: list[ResultColumn],
    is_all: bool,
    query: str,
    today: date,
) -> Iterator[str]:
    known = [
        (value, _label(names, row))
        for row, value in enumerate(amount.values)
        if value is not None
    ]
    if len(known) < 2:
        return
    times = [column for column in names if column.is_time]
    if len(times) == 1 and _are_different(times[0]):
        yield from _over_time(amount, times[0], query, today)
        if is_all:
            yield from total_of(amount, known)
        return
    if not is_all and len(known) > 2:
        yield from first_of_some(amount.name, known)
        return
    yield from extremes(amount.name, known)
    if is_all:
        yield from total_of(amount, known)
        yield from shares_of(amount, known)
        if amount.can_be_added_up:
            yield average_of(amount.name, known)


def _over_time(
    amount: ResultColumn, time: ResultColumn, query: str, today: date
) -> Iterator[str]:
    """Only periods that are complete can be compared."""
    points = sorted(
        (str(moment), value)
        for moment, value in zip(time.values, amount.values, strict=True)
        if moment is not None and value is not None
    )
    name = amount.name
    if points and is_unfinished([moment for moment, _ in points], today):
        end, _ = points.pop()
        yield f"{end} isn't over yet, so its {name} can't be compared."
    if len(points) > 2 and may_start_late(query):
        start, _ = points.pop(0)
        yield f"{start} may be counted only in part, so its {name} can't be compared."
    if len(points) < 2:
        return
    (start, first), (before, previous), (end, last) = points[0], points[-2], points[-1]
    yield f"{name} from {start} to {end}: {_change(first, last)}."
    if len(points) > 2:
        yield f"{name} from {before} to {end}: {_change(previous, last)}."
        labelled = [(value, f" for {moment}") for moment, value in points]
        yield from extremes(name, labelled)
        yield average_of(name, labelled)


def _change(before: float, after: float) -> str:
    """Such as "from 80 to 100, up by 20 (25%)"."""
    span = f"from {shown(before)} to {shown(after)}"
    change = after - before
    if change == 0:
        return f"{span}, no change"
    way = "up" if change > 0 else "down"
    # No percentage of nothing, or of a loss.
    percent = f" ({shown_percent(abs(change) / before)})" if before > 0 else ""
    return f"{span}, {way} by {shown(abs(change))}{percent}"


def _label(names: list[ResultColumn], row: int) -> str:
    """Which row it is: what its other columns say."""
    parts = [
        str(column.values[row])[:LONGEST_LABEL]
        for column in names[:3]
        if column.values[row] is not None
    ]
    if parts:
        return f" for {', '.join(parts)}"
    return f" without a {names[0].name}" if names else ""


def _are_different(column: ResultColumn) -> bool:
    known = [str(value) for value in column.values if value is not None]
    return len(set(known)) == len(known)
