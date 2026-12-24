"""Finds the table in a sheet: where its titles are, and the type of each column."""

from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from itertools import zip_longest
from typing import Any

from datalyst.connectors.files.excel.cells import clean_value, title_text
from datalyst.connectors.files.excel.column_kinds import ColumnKinds
from datalyst.connectors.files.names import column_names

HEADER_SEARCH_ROWS = 30
HEADER_FILL = 0.8
SPARSE_HEADER_FILL = 0.5


@dataclass
class Sheet:
    worksheet: Any
    header_row: int
    columns: list[str]
    types: list[str]

    @property
    def title(self) -> str:
        return self.worksheet.title

    def rows(self) -> Iterator[list[Any]]:
        """The clean values below the header, one for each column."""
        width = len(self.columns)
        for row in _data_rows(self.worksheet, self.header_row):
            yield [*row[:width], *[None] * (width - len(row))]


def read_sheet(worksheet: Any) -> Sheet | None:
    """None for a sheet without data."""
    worksheet.reset_dimensions()  # some exporters write wrong sheet sizes
    header_row = _find_header(worksheet)
    if header_row is None:
        return None
    header_cells = next(
        worksheet.iter_rows(min_row=header_row, max_row=header_row, values_only=True)
    )
    column_kinds = _column_kinds(_data_rows(worksheet, header_row))
    if not column_kinds:
        return None
    titles = [title_text(cell) for cell in header_cells]
    while titles and not titles[-1]:
        titles.pop()

    names, types = [], []
    for title, kinds in zip_longest(titles, column_kinds):
        names.append(title or "")
        types.append(kinds.sql_type() if kinds else "VARCHAR")
    return Sheet(worksheet, header_row, column_names(names), types)


def _find_header(worksheet: Any) -> int | None:
    """The number of the first row that looks like column titles: skips a title line
    or blank rows above the table."""
    rows = list(
        worksheet.iter_rows(min_row=1, max_row=HEADER_SEARCH_ROWS, values_only=True)
    )
    filled = [sum(1 for cell in row if title_text(cell)) for row in rows]
    widest = max(filled, default=0)
    if widest == 0:
        return None
    first_full = next(
        i for i, count in enumerate(filled) if count >= widest * HEADER_FILL
    )
    if not _only_text(rows[first_full]):
        # Values, not titles: a row of titles above can have some left empty.
        for i in range(first_full):
            if filled[i] >= widest * SPARSE_HEADER_FILL and _only_text(rows[i]):
                return i + 1
    return first_full + 1


def _only_text(row: tuple) -> bool:
    return all(isinstance(cell, str) for cell in row if title_text(cell))


def _data_rows(worksheet: Any, header_row: int) -> Iterator[list[Any]]:
    for row in worksheet.iter_rows(min_row=header_row + 1, values_only=True):
        values = [clean_value(cell) for cell in row]
        if any(value is not None for value in values):
            yield values


def _column_kinds(rows: Iterable[list[Any]]) -> list[ColumnKinds]:
    """Up to the last column with a value in it."""
    columns: list[ColumnKinds] = []
    for row in rows:
        while len(columns) < len(row):
            columns.append(ColumnKinds())
        for kinds, value in zip(columns, row, strict=False):
            if value is not None:
                kinds.add(value)
    while columns and columns[-1].is_empty:
        columns.pop()
    return columns
