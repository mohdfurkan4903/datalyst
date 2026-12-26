"""What stands out among the amounts of a column."""

from collections.abc import Iterator

from datalyst.agent.wording.columns import ResultColumn
from datalyst.agent.wording.numbers import shown, shown_percent

SHARES = 3

Known = tuple[float, str]  # an amount, and which row it is in


def extremes(name: str, known: list[Known]) -> Iterator[str]:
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


def first_of_some(name: str, known: list[Known]) -> Iterator[str]:
    """The last of the top 5 is not the lowest: there are others."""
    values = [value for value, _ in known]
    first, label = known[0]
    if values[0] == values[-1]:
        return
    if values == sorted(values, reverse=True):
        yield f"{name}: highest {shown(first)}{label}."
    elif values == sorted(values):
        yield f"{name}: lowest {shown(first)}{label}."


def total_of(amount: ResultColumn, known: list[Known]) -> Iterator[str]:
    if amount.can_be_added_up:
        yield f"{amount.name}: total {shown(sum(value for value, _ in known))}."


def average_of(name: str, known: list[Known]) -> str:
    return f"{name}: average {shown(sum(value for value, _ in known) / len(known))}."


def shares_of(amount: ResultColumn, known: list[Known]) -> Iterator[str]:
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
