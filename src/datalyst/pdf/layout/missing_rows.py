import re
from collections.abc import Sequence

from datalyst.pdf.layout.text_lines import TextLine, group_into_lines
from datalyst.pdf.page_content import Grid, PageContent

LONGEST_SHOWN = 80


def report_missing_rows(
    page: PageContent, grids: Sequence[Grid], earlier_grids: Sequence[Grid]
) -> None:
    """Adds a doubt for each line that looks like a row of a table, but is in none."""
    known_rows = {
        _letters_and_digits("".join(row))
        for grid in [*grids, *earlier_grids]
        for row in grid.cells
    }
    for line in group_into_lines(page.words):
        # Each value is only looked for inside the row: a text on two lines is one cell.
        values = [_letters_and_digits(cell.text) for cell in line.cells]
        if len(values) < 2 or any(
            all(value in row for value in values) for row in known_rows
        ):
            continue
        for grid in grids:
            if _looks_like_row_of(grid, line):
                shown = " | ".join(cell.text for cell in line.cells)[:LONGEST_SHOWN]
                grid.doubts.append(
                    f'Page {page.number}: "{shown}" looks like a row, but is not in '
                    "the table. Add it if it belongs there."
                )
                break


def _looks_like_row_of(grid: Grid, line: TextLine) -> bool:
    columns = {
        column
        for cell in line.cells
        for column, (left, right) in enumerate(grid.column_ranges)
        if cell.x0 < right and cell.x1 > left
    }
    return len(columns) == len(line.cells) and (
        2 * len(columns) > len(grid.column_ranges)
    )


def _letters_and_digits(text: str) -> str:
    return re.sub(r"[\W_]+", "", text)
