"""Finds the titles of a table's columns."""

from datetime import date, datetime
from itertools import pairwise, zip_longest
from typing import Any, NamedTuple

from datalyst.connectors.files.excel.areas import is_label, is_year
from datalyst.connectors.files.excel.cells import title_text
from datalyst.connectors.files.excel.merged import MergedCells, Row

SEARCH_ROWS = 30
HEADER_FILL = 0.8
SPARSE_HEADER_FILL = 0.5
NO_TITLES = "The first row holds values, not titles, so the columns are numbered."


class Titles(NamedTuple):
    last_row: int  # the values begin below it
    names: list[str]  # empty for a column without a title
    notes: list[str]


def find_titles(rows: list[Row], merged: MergedCells) -> Titles | None:
    """In the first rows of a table. None when they are all empty."""
    found = _full_row(rows)
    if found is None:
        return None
    for upper, lower in zip(range(found + 1), range(1, len(rows)), strict=False):
        if names := _two_lines(rows[upper], rows[lower], merged):
            return Titles(rows[lower][0], names, _left_out(rows[:upper]))
    number, titles = rows[found]
    left_out = _left_out(rows[:found])
    if _are_values(titles, [values for _, values in rows[found + 1 :]]):
        return Titles(number - 1, [], [NO_TITLES, *left_out])
    return Titles(number, [title_text(title) for title in titles], left_out)


def _full_row(rows: list[Row]) -> int | None:
    """The place of the first row that looks like titles: skips a title line or blank
    rows above the table."""
    filled = [_count(values) for _, values in rows]
    widest = max(filled, default=0)
    if widest == 0:
        return None
    first_full = next(
        i for i, count in enumerate(filled) if count >= widest * HEADER_FILL
    )
    if not _only_text(rows[first_full][1]):
        # Values, not titles: a row of titles above can have some left empty.
        for i in range(first_full):
            if filled[i] >= widest * SPARSE_HEADER_FILL and _only_text(rows[i][1]):
                return i
    return first_full


def _two_lines(upper: Row, lower: Row, merged: MergedCells) -> list[str] | None:
    """The names, when merged titles have others below them: Region, 2025 Q1, 2025 Q2.
    None when the lower row is no second line of titles."""
    number, groups = upper
    _, parts = lower
    if lower[0] != number + 1 or _count(groups) < 2:
        return None
    group_of = {
        column: groups[columns[0]]
        for columns in merged.wide(number)
        if columns[0] < len(groups) and groups[columns[0]] is not None
        for column in columns
    }
    if not group_of:
        return None
    names = []
    for column, (title, part) in enumerate(zip_longest(groups, parts)):
        group = group_of.get(column)
        is_part = group is not None and part is not None and is_label(part)
        is_whole = group is None and (title is None or part is None)
        if not (is_part or is_whole):
            return None
        names.append(" ".join(title_text(text) for text in (group or title, part)))
    return [name.strip() for name in names]


def _are_values(titles: list[Any], rows_below: list[list[Any]]) -> bool:
    """Whether the row is the first of the values, in a sheet without titles: it has a
    number or a date above others like it. Years and 1, 2, 3 can be titles."""
    numbers = [value for value in titles if type(value) is int]
    if len(numbers) > 2 and all(b - a == 1 for a, b in pairwise(numbers)):
        return False
    return any(
        _kind(title) is not str
        and (below := [v[i] for v in rows_below if i < len(v) and v[i] is not None])
        and all(_kind(value) is _kind(title) for value in below)
        and (not is_year(title) or all(map(is_year, below)))
        for i, title in enumerate(titles)
        if title is not None
    )


def _kind(value: Any) -> type:
    if isinstance(value, bool | str):
        return type(value)
    if isinstance(value, datetime | date):
        return date
    return float if isinstance(value, int | float) else type(value)


def _left_out(rows: list[Row]) -> list[str]:
    """A note when more than a title line is above the table."""
    numbers = [number for number, values in rows if _count(values) > 1]
    if not numbers:
        return []
    return [
        f"Left out as lines above the table: rows {numbers[0]} to {numbers[-1]}."
        if len(numbers) > 1
        else f"Left out as a line above the table: row {numbers[0]}."
    ]


def _count(values: list[Any]) -> int:
    return sum(1 for value in values if value is not None)


def _only_text(values: list[Any]) -> bool:
    return all(isinstance(value, str) for value in values if value is not None)
