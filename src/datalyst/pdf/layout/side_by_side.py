from dataclasses import replace

from datalyst.pdf.layout.patterns import looks_like_amount
from datalyst.pdf.page_content import Grid

ROWS_WITH_NAMES = 3
MOST_TABLES = 4


def split_side_by_side(grid: Grid) -> list[Grid]:
    """Tables next to each other share their rows. The same names of columns, twice or
    more in one row, show it."""
    width = len(grid.cells[0])
    for header_row, row in enumerate(grid.cells[:ROWS_WITH_NAMES]):
        if starts := _starts_of_tables(row):
            ends = [*starts[1:], width]
            return [
                _cut_out(grid, header_row, start, end)
                for start, end in zip(starts, ends, strict=True)
            ]
    return [grid]


def _starts_of_tables(row: list[str]) -> list[int] | None:
    named = [column for column, name in enumerate(row) if name]
    if not named or named[0] != 0:
        return None
    for table_count in range(2, MOST_TABLES + 1):
        size, left_over = divmod(len(named), table_count)
        if size < 2 or left_over:
            continue
        names = [row[column].lower() for column in named]
        first_names = names[:size]
        is_repeated = names == first_names * table_count
        if is_repeated and _look_like_column_names(first_names):
            return named[::size]
    return None


def _look_like_column_names(names: list[str]) -> bool:
    are_different = len(set(names)) == len(names)
    return are_different and not any(map(looks_like_amount, names))


def _cut_out(grid: Grid, header_row: int, start: int, end: int) -> Grid:
    texts_above = [
        text for row in grid.cells[:header_row] for text in row[start:end] if text
    ]
    rows = [
        i for i in range(header_row, len(grid.cells)) if any(grid.cells[i][start:end])
    ]
    column_width = (grid.right - grid.left) / len(grid.cells[0])
    return replace(
        grid,
        cells=[grid.cells[i][start:end] for i in rows],
        covered=[grid.covered[i][start:end] for i in rows],
        left=grid.left + start * column_width,
        right=grid.left + end * column_width,
        title=" ".join(texts_above) or grid.title,
        doubts=list(grid.doubts),
    )
