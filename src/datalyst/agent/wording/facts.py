"""What people want to know about the rows of an answer, calculated here: language
models are bad at arithmetic."""

import re
from collections.abc import Iterator
from datetime import date
from itertools import combinations

from datalyst.agent.wording.columns import ResultColumn, columns_of
from datalyst.agent.wording.numbers import shown, shown_percent
from datalyst.agent.wording.periods import is_unfinished, may_start_late
from datalyst.core.models import QueryResult

MOST_AMOUNTS = 4
SHARES = 3
LONGEST_LABEL = 80


Known = tuple[float, str]  # an amount, and which row it is in

# The query itself kept only some rows, as for "the top 5".
_KEEPS_SOME = re.compile(
    r"\b(limit|top|rownum|fetch\s+(first|next)|row_number|rank|dense_rank)\b",
    re.IGNORECASE,
)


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
    is_all = not _KEEPS_SOME.search(query)
    facts = [_how_many(result.row_count, is_all)]
    for amount in amounts:
        facts += _about_amount(amount, names, is_all, query, today)
    return facts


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
            yield from _total(amount, known)
        return
    yield from _extremes(amount.name, known)
    if is_all:
        yield from _total(amount, known)
        yield from _shares(amount, known)
        if amount.can_be_added_up:
            yield _average(amount.name, known)


def _extremes(name: str, known: list[Known]) -> Iterator[str]:
    (highest, at_highest) = max(known, key=_value_of)
    (lowest, at_lowest) = min(known, key=_value_of)
    if highest == lowest:
        yield f"{name} is the same everywhere: {shown(highest)}."
    elif len(known) == 2:
        more = f"{shown(highest - lowest)}"
        if lowest > 0:
            more += f" ({shown_percent((highest - lowest) / lowest)})"
        yield f"{name}{at_highest} is higher than{at_lowest or ' the other'} by {more}."
    else:
        yield (
            f"{name}: highest {shown(highest)}{at_highest}, "
            f"lowest {shown(lowest)}{at_lowest}."
        )


def _total(amount: ResultColumn, known: list[Known]) -> Iterator[str]:
    if amount.can_be_added_up:
        yield f"{amount.name}: total {shown(sum(value for value, _ in known))}."


def _average(name: str, known: list[Known]) -> str:
    return f"{name}: average {shown(sum(value for value, _ in known) / len(known))}."


def _shares(amount: ResultColumn, known: list[Known]) -> Iterator[str]:
    ranked = sorted(known, key=_value_of, reverse=True)
    total = sum(value for value, _ in ranked)
    is_even = ranked[0][0] == ranked[-1][0]
    if not amount.can_be_added_up or ranked[-1][0] < 0 or total <= 0 or is_even:
        return
    name = amount.name
    for value, label in ranked[:SHARES]:
        if label:
            share = shown_percent(value / total)
            yield f"{share} of the total {name} is{label}."
    if len(ranked) > SHARES:
        together = sum(value for value, _ in ranked[:SHARES]) / total
        yield f"The highest {SHARES} together: {shown_percent(together)} of {name}."


def _value_of(known: Known) -> float:
    return known[0]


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
        yield from _extremes(name, labelled)
        yield _average(name, labelled)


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
