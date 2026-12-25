from collections.abc import Sequence
from itertools import pairwise

from datalyst.pdf.geometry import ranges_overlap
from datalyst.pdf.layout.text_lines import TextCell, TextLine
from datalyst.pdf.page_content import LEFT, ColumnRange, is_from_scan

LONGEST_NAME_ENDING = 3


def find_column_ranges(lines: Sequence[TextLine]) -> list[ColumnRange]:
    """The left and right side of each column, taken first from the fullest lines."""
    columns: list[list[float]] = []
    wide_cells: list[TextCell] = []
    for line in sorted(lines, key=lambda line: -len(line.cells)):
        for cell in line.cells:
            crossed = [column for column in columns if _overlaps(cell, column)]
            if not crossed:
                columns.append([cell.x0, cell.x1])
            elif len(crossed) == 1:
                _widen(crossed[0], cell, columns)
            else:
                wide_cells.append(cell)
    return _merge_parts_of_one_column(sorted(columns), lines, wide_cells)


def place_in_columns(
    line: TextLine, columns: Sequence[ColumnRange]
) -> tuple[list[str], list[str | None]]:
    """The text in each column, and which columns a wide cell to the left covers."""
    texts: list[list[str]] = [[] for _ in columns]
    covered: list[str | None] = [None] * len(columns)
    for cell in line.cells:
        crossed = columns_crossed_by(cell, columns)
        if _is_one_value_per_column(cell, [columns[i] for i in crossed]):
            for word in cell.words:
                nearest = _nearest_column(word["x0"], word["x1"], columns)
                texts[nearest].append(word["text"])
        else:
            first, *others = crossed or [_nearest_column(cell.x0, cell.x1, columns)]
            texts[first].append(cell.text)
            for i in others:
                covered[i] = LEFT
    row = [" ".join(parts) for parts in texts]
    return row, [
        None if text else side for text, side in zip(row, covered, strict=True)
    ]


def columns_crossed_by(cell: TextCell, columns: Sequence[ColumnRange]) -> list[int]:
    return [i for i, column in enumerate(columns) if _overlaps(cell, column)]


def _overlaps(cell: TextCell, column: Sequence[float]) -> bool:
    return ranges_overlap(cell.x0, cell.x1, column[0], column[1])


def _widen(column: list[float], cell: TextCell, columns: Sequence[list[float]]) -> None:
    """Stretches the column to the size of the cell, but not into its neighbours."""
    left, right = column
    others = [other for other in columns if other is not column]
    free_from = max((end for _, end in others if end <= left), default=float("-inf"))
    free_to = min(
        (start for start, _ in others if start >= right), default=float("inf")
    )
    column[0] = max(min(left, cell.x0), free_from)
    column[1] = min(max(right, cell.x1), free_to)


def _merge_parts_of_one_column(
    columns: Sequence[list[float]],
    lines: Sequence[TextLine],
    wide_cells: Sequence[TextCell],
) -> list[ColumnRange]:
    merged: list[list[float]] = []
    for column in columns:
        if merged and (
            _is_mostly_written_across(merged[-1], column, lines, wide_cells)
            or _is_end_of_a_name(merged[-1], column, lines)
        ):
            merged[-1][1] = column[1]
        else:
            merged.append(column)
    return [(left, right) for left, right in merged]


def _is_mostly_written_across(
    left: Sequence[float],
    right: Sequence[float],
    lines: Sequence[TextLine],
    wide_cells: Sequence[TextCell],
) -> bool:
    cells_across_both = sum(
        cell.x0 < left[1] and cell.x1 > right[0] for cell in wide_cells
    )
    lines_with_both = 0
    for line in lines:
        has_left = any(
            _overlaps(cell, left) and cell.x1 <= right[0] for cell in line.cells
        )
        has_right = any(
            _overlaps(cell, right) and cell.x0 >= left[1] for cell in line.cells
        )
        lines_with_both += has_left and has_right
    return cells_across_both > lines_with_both


def _is_end_of_a_name(
    left: Sequence[float], right: Sequence[float], lines: Sequence[TextLine]
) -> bool:
    """On a scan, the last letters of a name can stand apart and look like a column of
    their own: close to the name, with nothing below them."""
    inside = [
        (line, cell) for line in lines for cell in line.cells if _overlaps(cell, right)
    ]
    if len(inside) != 1:
        return False
    line, ending = inside[0]
    if not is_from_scan(ending.words[0]) or len(ending.text) > LONGEST_NAME_ENDING:
        return False
    close = [
        cell for cell in line.cells if 0 <= ending.x0 - cell.x1 < 1.2 * line.height
    ]
    return bool(close) and _overlaps(close[0], left)


def _is_one_value_per_column(cell: TextCell, crossed: Sequence[ColumnRange]) -> bool:
    """Whether values that stand close to each other were taken for one: there is a gap
    between two words at each border of the columns."""
    borders = [(end + start) / 2 for (_, end), (start, _) in pairwise(sorted(crossed))]
    return bool(borders) and all(
        any(
            before["x1"] <= border + 1 and word["x0"] >= border - 1
            for before, word in pairwise(cell.words)
        )
        for border in borders
    )


def _nearest_column(x0: float, x1: float, columns: Sequence[ColumnRange]) -> int:
    def distance(i: int) -> float:
        left, right = columns[i]
        return max(x0, left) - min(x1, right)

    return min(range(len(columns)), key=distance)
