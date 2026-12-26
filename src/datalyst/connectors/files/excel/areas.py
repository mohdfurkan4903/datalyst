"""Finds the tables of a sheet that lie below each other."""

from collections import Counter
from collections.abc import Iterable
from itertools import chain, pairwise
from typing import Any, NamedTuple

from datalyst.connectors.files.excel.merged import Row

# The rest of a sheet with more stays in the last one.
MOST_TABLES = 20
FEWEST_ROWS = 3  # of a table: its titles and two more
# Text that stands for a missing value, and so is no title.
PLACEHOLDERS = frozenset(
    {"-", "–", "—", "?", "n/a", "na", "n.a.", "nil", "none", "null", "tbd", "unknown"}
)


class Area(NamedTuple):
    first_row: int
    last_row: int | None = None  # None: to the end of the sheet


class _Columns:
    """What the columns of the area read so far hold."""

    def __init__(self) -> None:
        self._rows = 0
        self._seen: set[int] = set()
        self._values: Counter[int] = Counter()  # numbers, dates and the like
        self._mixed: set[int] = set()  # with text below the first value

    def add(self, cells: list[Any]) -> None:
        self._rows += len(_filled(cells)) > 1
        for column in _filled(cells):
            self._seen.add(column)
            if not isinstance(cells[column], str):
                self._values[column] += 1
            elif self._values[column] and is_label(cells[column]):
                self._mixed.add(column)

    def is_table(self) -> bool:
        """Not only lines above a table, such as who made it and when."""
        has_values = any(
            self._holds_values(column) and count >= FEWEST_ROWS - 1
            for column, count in self._values.items()
        )
        return self._rows >= FEWEST_ROWS and has_values

    def differ_from(self, titles: list[Any], next_cells: list[Any]) -> bool:
        """Whether there is a title where the area has values, or nothing at all, or
        a value below it where the area has only text."""
        return any(
            isinstance(titles[column], str)
            and (self._holds_values(column) or column not in self._seen)
            for column in _filled(titles)
        ) or any(
            not isinstance(next_cells[column], str)
            and column in self._seen
            and not self._values[column]
            for column in _filled(next_cells)
        )

    def _holds_values(self, column: int) -> bool:
        return self._values[column] > 0 and column not in self._mixed


def find_areas(rows: Iterable[Row]) -> list[Area]:
    """A new table begins after an empty row, with titles: text in a column where the
    table above has values, or above values where that has text. A line of one cell,
    such as a heading, may be between."""
    starts, ends = [1], []
    columns = _Columns()
    empty_row = None  # the last one, until a row with several cells follows
    for (number, values), (_, next_values) in pairwise(chain(rows, [(0, [])])):
        if not _filled(values):
            empty_row = number
            continue
        if empty_row is not None:
            if len(_filled(values)) == 1:
                continue  # perhaps the heading of the next table
            if (
                len(starts) < MOST_TABLES
                and len(_filled(next_values)) > 1
                and _look_like_titles(values)
                and columns.differ_from(values, next_values)
            ):
                if columns.is_table():
                    ends.append(empty_row)
                    starts.append(empty_row + 1)
                columns = _Columns()
            empty_row = None
        columns.add(values)
    return [Area(*area) for area in zip(starts, [*ends, None], strict=True)]


def _look_like_titles(values: list[Any]) -> bool:
    texts = [values[column] for column in _filled(values)]
    return (
        all(is_label(text) for text in texts)
        and len({str(text).lower() for text in texts}) > 1
    )


def is_label(value: Any) -> bool:
    """Whether it can be the title of a column: text, or a year."""
    if isinstance(value, str):
        return value.lower() not in PLACEHOLDERS
    return is_year(value)


def is_year(value: Any) -> bool:
    return type(value) is int and 1900 <= value <= 2100


def _filled(values: list[Any]) -> list[int]:
    return [column for column, value in enumerate(values) if value is not None]
