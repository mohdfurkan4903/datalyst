from dataclasses import replace

from datalyst.pdf.drafts.detached_symbols import rejoin_detached_symbols
from datalyst.pdf.drafts.header import column_titles, count_header_rows
from datalyst.pdf.drafts.open_table import OpenTable, Rows
from datalyst.pdf.page_content import ABOVE, LEFT, Covered, Grid


def read_grid(grid: Grid) -> OpenTable | None:
    """Tells the names of the columns from the rows. None if nothing is left of it."""
    rows = [list(row) for row in grid.cells]
    covered = [list(sides) for sides in grid.covered]
    if grid.header_rows is None:
        rows, covered = _move_title_rows_to_title(grid, rows, covered)
    rejoin_detached_symbols(rows)

    used_rows = [i for i, row in enumerate(rows) if any(row)]
    used_columns = [
        column
        for column in range(len(rows[0]))
        if grid.continues_previous_page or any(row[column] for row in rows)
    ]
    if not used_rows or len(used_columns) < 2:
        return None
    rows = [[rows[i][column] for column in used_columns] for i in used_rows]
    covered = [[covered[i][column] for column in used_columns] for i in used_rows]

    if _is_form(rows) and not grid.header_rows:
        return _read_form(grid, rows)
    return _read_table(grid, rows, covered, used_columns)


def read_grid_without_header(grid: Grid) -> OpenTable | None:
    return read_grid(replace(grid, header_rows=0))


def _move_title_rows_to_title(
    grid: Grid, rows: Rows, covered: Covered
) -> tuple[Rows, Covered]:
    """A title written across the whole table is not a row of names."""
    while len(rows) > 2 and _is_written_across(rows[0], covered[0]):
        grid.title = grid.title or "".join(rows[0])
        rows, covered = rows[1:], covered[1:]
    return rows, covered


def _is_written_across(row: list[str], sides: list[str | None]) -> bool:
    return sum(map(bool, row)) == 1 and sides.count(LEFT) >= len(row) - 1


def _is_form(rows: Rows) -> bool:
    """A list such as "Name: Jane Doe", which has no header."""
    if len(rows[0]) != 2 or not rows[0][0].endswith(":"):
        return False
    return sum(label.endswith(":") for label, _ in rows) > 0.7 * len(rows)


def _read_form(grid: Grid, rows: Rows) -> OpenTable:
    return OpenTable(
        grid=grid,
        pages=[grid.page],
        columns=["field", "value"],
        rows=[[label.rstrip(": "), value] for label, value in rows],
        has_header=True,
        doubts=list(grid.doubts),
        used_columns=[0, 1],
    )


def _read_table(
    grid: Grid, rows: Rows, covered: Covered, used_columns: list[int]
) -> OpenTable:
    header_rows = grid.header_rows
    if header_rows is None:
        header_rows = count_header_rows(rows, covered)
    header, data_rows = rows[:header_rows], rows[header_rows:]
    _fill_merged_cells_down(data_rows, covered[header_rows:])
    return OpenTable(
        grid=grid,
        pages=[grid.page],
        columns=column_titles(header, covered[:header_rows], len(used_columns)),
        rows=_join_wrapped_labels(data_rows),
        has_header=header_rows > 0,
        doubts=list(grid.doubts),
        used_columns=used_columns,
    )


def _fill_merged_cells_down(rows: Rows, covered: Covered) -> None:
    for i in range(1, len(rows)):
        for column, side in enumerate(covered[i]):
            if side == ABOVE and not rows[i][column]:
                rows[i][column] = rows[i - 1][column]


def _join_wrapped_labels(rows: Rows) -> Rows:
    """A label that goes on in the next line belongs to the values of that line."""
    joined: Rows = []
    for row in rows:
        if joined and _is_continued_by(joined[-1], row):
            joined[-1] = [f"{joined[-1][0]} {row[0]}", *row[1:]]
        else:
            joined.append(row)
    return joined


def _is_continued_by(before: list[str], row: list[str]) -> bool:
    label, *values = before
    is_lone_label = bool(label) and not any(values) and not label.endswith(":")
    return is_lone_label and row[0][:1].islower()
