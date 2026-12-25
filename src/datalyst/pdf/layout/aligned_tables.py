from collections.abc import Sequence
from itertools import dropwhile

from datalyst.pdf.layout.column_ranges import (
    columns_crossed_by,
    find_column_ranges,
    place_in_columns,
)
from datalyst.pdf.layout.headings import find_amount_unit, find_headings, find_title
from datalyst.pdf.layout.located_grid import LocatedGrid
from datalyst.pdf.layout.row_blocks import FEWEST_ROWS
from datalyst.pdf.layout.table_checks import has_enough_full_rows, is_table
from datalyst.pdf.layout.table_regions import WIDEST_GAP, find_table_regions
from datalyst.pdf.layout.text_lines import TextLine
from datalyst.pdf.layout.wrapped_rows import join_wrapped_rows
from datalyst.pdf.page_content import ColumnRange, Grid, PageContent


def find_aligned_tables(
    lines: Sequence[TextLine], page: PageContent
) -> list[LocatedGrid]:
    """Tables without lines, whose columns are only lined up with white space."""
    tables = []
    for region in find_table_regions(lines):
        columns = find_column_ranges(region)
        if len(columns) < 2:
            continue
        table = _aligned_table(region, columns, page)
        table.grid.title = find_title(lines, table.top)
        table.grid.headings = [line.text for line in find_headings(lines, table.top)]
        table.grid.amount_unit = find_amount_unit(lines, table.top)
        if is_table(table.grid.cells, table.grid.title):
            tables.append(table)
    return tables


def find_continued_table(
    lines: Sequence[TextLine], last_grid: Grid, page: PageContent
) -> tuple[list[LocatedGrid], Sequence[TextLine]]:
    """Returns the rows at the top of a page that belong to the table of the page before,
    however few, and the other lines."""
    columns = last_grid.column_ranges
    rows = list(dropwhile(lambda line: line.text in last_grid.headings, lines))
    end = _end_of_continued_rows(rows, columns)
    if not any(len(line.cells) > 1 for line in rows[:end]):
        return [], lines
    table = _aligned_table(rows[:end], columns, page, fewest_rows=1)
    table.grid.continues_previous_page = True
    table.grid.headings = last_grid.headings
    if not has_enough_full_rows(table.grid.cells):
        return [], lines
    return [table], rows[end:]


def _end_of_continued_rows(
    lines: Sequence[TextLine], columns: Sequence[ColumnRange]
) -> int:
    end = 0
    for i, line in enumerate(lines):
        if i and line.top - lines[i - 1].bottom > WIDEST_GAP * line.height:
            break
        crossed_by_cells = [columns_crossed_by(cell, columns) for cell in line.cells]
        if not _fits_into_columns(crossed_by_cells, len(columns)):
            break
        first_columns = {crossed[0] for crossed in crossed_by_cells}
        continues_text = first_columns != {0} and end == i
        if len(first_columns) > 1 or continues_text:
            end = i + 1
    return end


def _fits_into_columns(crossed_by_cells: Sequence[list[int]], columns: int) -> bool:
    if not all(crossed_by_cells):
        return False
    filled = len({column for crossed in crossed_by_cells for column in crossed})
    has_wide_cell = any(len(crossed) > 1 for crossed in crossed_by_cells)
    return not has_wide_cell or filled >= max(3, 0.7 * columns)


def _aligned_table(
    lines: Sequence[TextLine],
    columns: Sequence[ColumnRange],
    page: PageContent,
    fewest_rows: int = FEWEST_ROWS,
) -> LocatedGrid:
    placed = [place_in_columns(line, columns) for line in lines]
    rows = join_wrapped_rows(
        lines,
        [row for row, _ in placed],
        [covered for _, covered in placed],
        page.horizontal_rules,
        fewest_rows,
    )
    grid = Grid(
        page.number,
        rows.cells,
        rows.covered,
        left=columns[0][0],
        right=columns[-1][1],
        column_ranges=list(columns),
        doubts=rows.doubts,
    )
    return LocatedGrid(grid, lines[0].top)
