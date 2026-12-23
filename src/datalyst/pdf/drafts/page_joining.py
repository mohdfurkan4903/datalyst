from collections.abc import Iterable, Sequence

from datalyst.pdf.drafts.amounts import is_amount
from datalyst.pdf.drafts.grid_reading import read_grid, read_grid_without_header
from datalyst.pdf.drafts.open_table import OpenTable
from datalyst.pdf.page_content import Grid

MOST_SHIFT = 25
FEWEST_COLUMNS_TO_JOIN_A_ROW = 3


def join_pages(grids: Iterable[Grid]) -> list[OpenTable]:
    """Reads the grids, and joins those that are one table over several pages."""
    tables: list[OpenTable] = []
    for grid in grids:
        table = read_grid(grid)
        if table is None:
            continue
        if tables and grid.continues_previous_page:
            table = _aligned_to_previous_page(tables[-1], table)
        if tables and _is_same_table(tables[-1], table):
            _append_rows(tables[-1], table)
        else:
            tables.append(table)
    return tables


def _aligned_to_previous_page(before: OpenTable, table: OpenTable) -> OpenTable:
    """A column can be empty on one of the pages, and a row of texts at the top of a page
    is not a header unless it repeats the names."""
    names = [
        table.columns[column]
        for column in before.used_columns
        if column < len(table.columns)
    ]
    repeats_names = _lowercase(names) == _lowercase(before.columns)
    if table.has_header and not repeats_names:
        table = read_grid_without_header(table.grid) or table
    width = len(table.columns)
    if before.used_columns == table.used_columns or max(before.used_columns) >= width:
        return table

    newly_used = [
        column
        for column in range(width)
        if column not in before.used_columns and any(row[column] for row in table.rows)
    ]
    if newly_used:
        _add_empty_columns(before, newly_used)
    used = before.used_columns
    table.columns = [table.columns[column] for column in used]
    table.rows = [[row[column] for column in used] for row in table.rows]
    table.used_columns = used
    return table


def _add_empty_columns(table: OpenTable, new_columns: Sequence[int]) -> None:
    all_columns = sorted([*table.used_columns, *new_columns])

    def widened(row: list[str]) -> list[str]:
        values = dict(zip(table.used_columns, row, strict=True))
        return [values.get(column, "") for column in all_columns]

    table.columns = widened(table.columns)
    table.rows = [widened(row) for row in table.rows]
    table.used_columns = all_columns


def _is_same_table(before: OpenTable, table: OpenTable) -> bool:
    upper, lower = before.grid, table.grid
    is_split_by_page_end = (
        lower.page == before.pages[-1] + 1
        and lower.is_first_on_page
        and upper.is_last_on_page
    )
    if (
        not is_split_by_page_end
        or len(before.columns) != len(table.columns)
        or upper.is_scanned != lower.is_scanned
    ):
        return False
    if table.has_header:
        return _lowercase(table.columns) == _lowercase(before.columns)
    # Two scanned pages never lie at exactly the same place.
    return upper.is_scanned or (
        abs(upper.left - lower.left) < MOST_SHIFT
        and abs(upper.right - lower.right) < MOST_SHIFT
    )


def _append_rows(before: OpenTable, table: OpenTable) -> None:
    rows = table.rows
    if before.rows and rows and _is_cut_by_page_end(before.rows[-1], rows[0]):
        parts = zip(before.rows[-1], rows[0], strict=True)
        before.rows[-1] = [" ".join(filter(None, texts)) for texts in parts]
        rows = rows[1:]
    before.rows += rows
    before.pages += table.pages
    before.grid.is_last_on_page = table.grid.is_last_on_page
    before.doubts += table.doubts


def _is_cut_by_page_end(last: list[str], first: list[str]) -> bool:
    """Whether the page ended in the middle of a row: one of the parts has no label, and
    only the rest of texts that the other one has too."""
    if len(last) < FEWEST_COLUMNS_TO_JOIN_A_ROW or bool(last[0]) == bool(first[0]):
        return False
    whole, rest = (last, first) if last[0] else (first, last)
    return all(
        text and not is_amount(rest_of_text)
        for text, rest_of_text in zip(whole, rest, strict=True)
        if rest_of_text
    )


def _lowercase(names: Iterable[str]) -> list[str]:
    return [name.lower() for name in names]
