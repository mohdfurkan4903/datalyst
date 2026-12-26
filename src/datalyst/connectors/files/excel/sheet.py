"""Finds the tables in a sheet, and the type of each column."""

from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from itertools import islice, zip_longest
from typing import Any

from datalyst.connectors.files.excel.areas import Area, find_areas
from datalyst.connectors.files.excel.cells import clean_value
from datalyst.connectors.files.excel.column_kinds import ColumnKinds
from datalyst.connectors.files.excel.merged import MergedCells, Row
from datalyst.connectors.files.excel.titles import SEARCH_ROWS, find_titles
from datalyst.connectors.files.names import column_names


@dataclass
class SheetTable:
    worksheet: Any
    title: str  # of the sheet, with a number after it unless it is the main table
    area: Area  # below the titles
    merged: MergedCells
    columns: list[str]
    types: list[str]
    notes: list[str]

    def rows(self) -> Iterator[list[Any]]:
        """The clean values below the titles, one for each column."""
        width = len(self.columns)
        for row in _filled_rows(self.worksheet, self.area, self.merged, set()):
            yield [*row[:width], *[None] * (width - len(row))]


def read_sheet(worksheet: Any) -> list[SheetTable]:
    """Its tables; none for a sheet without data."""
    worksheet.reset_dimensions()  # some exporters write wrong sheet sizes
    merged = MergedCells.of(worksheet)
    areas = find_areas(_rows(worksheet, Area(1)))
    found = [_read_table(worksheet, area, merged) for area in areas]
    tables = [table for table in found if table is not None]
    if len(tables) > 1:
        tables = _main_first(tables)
        for number, table in enumerate(tables[1:], start=2):
            table.title = f"{worksheet.title} {number}"
        note = f"The sheet '{worksheet.title}' has {len(tables)} tables."
        tables[0].notes.insert(0, note)
    return tables


def _main_first(tables: list[SheetTable]) -> list[SheetTable]:
    """The widest table near the top has the name of the sheet, also when a small one
    is added above it."""
    near_top = [t for t in tables if t.area.first_row <= SEARCH_ROWS] or tables[:1]
    main = max(near_top, key=lambda table: len(table.columns))
    return [main, *(table for table in tables if table is not main)]


def _read_table(worksheet: Any, area: Area, merged: MergedCells) -> SheetTable | None:
    first_rows = list(islice(_rows(worksheet, area), SEARCH_ROWS))
    titles = find_titles(first_rows, merged)
    if titles is None:
        return None
    below = Area(titles.last_row + 1, area.last_row)
    filled: set[int] = set()
    kinds = _column_kinds(_filled_rows(worksheet, below, merged, filled))
    if not kinds:
        return None
    names = list(titles.names)
    while names and not names[-1]:
        names.pop()
    columns = column_names(
        [name or "" for name, _ in zip_longest(names, kinds, fillvalue=None)]
    )
    types = [kind.sql_type() for kind in kinds]
    types += ["VARCHAR"] * (len(columns) - len(types))
    notes = [*titles.notes, *_merged_notes(filled, columns, types)]
    title = worksheet.title
    return SheetTable(worksheet, title, below, merged, columns, types, notes)


def _merged_notes(filled: set[int], columns: list[str], types: list[str]) -> list[str]:
    if not filled:
        return []
    names = ", ".join(columns[column] for column in sorted(filled))
    note = f"Merged cells: each row they cover has their value ({names})."
    numbers = [columns[i] for i in sorted(filled) if types[i] in ("BIGINT", "DOUBLE")]
    if numbers:
        note += f" A sum of {', '.join(numbers)} counts it once for each row."
    return [note]


def _rows(worksheet: Any, area: Area) -> Iterator[Row]:
    rows = worksheet.iter_rows(
        min_row=area.first_row, max_row=area.last_row, values_only=True
    )
    for number, row in enumerate(rows, start=area.first_row):
        yield number, [clean_value(cell) for cell in row]


def _filled_rows(
    worksheet: Any, area: Area, merged: MergedCells, filled: set[int]
) -> Iterator[list[Any]]:
    """The rows with a value in them, and in those the values of merged cells."""
    rows = (
        (number, values)
        for number, values in _rows(worksheet, area)
        if any(value is not None for value in values)
    )
    for _, values in merged.fill_down(rows, filled):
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
