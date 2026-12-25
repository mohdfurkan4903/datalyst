from collections.abc import Sequence
from itertools import pairwise
from statistics import median

from datalyst.pdf.page_content import ColumnRange, Word
from datalyst.pdf.scan.ruled_line import (
    RuledLine,
    group_by_place,
    horizontal_line,
    is_horizontal,
    is_vertical,
    vertical_line,
)

WIDEST_GAP = 8
SAME_LINE = 4
CLEARLY_SEEN = 0.6
FAINTLY_SEEN = 0.2


def repair_ruled_lines(
    lines: Sequence[RuledLine], words: Sequence[Word]
) -> list[RuledLine]:
    vertical = _joined_vertical_lines([line for line in lines if is_vertical(line)])
    horizontal: list[RuledLine] = []
    detected = [line for line in lines if is_horizontal(line)]
    for pieces in group_by_place(detected, "top"):
        horizontal += _stretched_over_columns(pieces, vertical, words)
    return [*horizontal, *missing_outer_lines(horizontal, vertical), *vertical]


def _joined_vertical_lines(lines: Sequence[RuledLine]) -> list[RuledLine]:
    joined = []
    for pieces in group_by_place(lines, "x0"):
        first, *others = sorted(pieces, key=lambda piece: piece["top"])
        joined.append(first)
        # A wider gap can be a merged cell.
        for piece in others:
            last = joined[-1]
            is_same_line = piece["top"] - last["bottom"] < WIDEST_GAP
            if is_same_line:
                bottom = max(last["bottom"], piece["bottom"])
                joined[-1] = vertical_line(last["x0"], last["top"], bottom)
            else:
                joined.append(piece)
    return joined


def missing_outer_lines(
    horizontal: Sequence[RuledLine], vertical: Sequence[RuledLine]
) -> list[RuledLine]:
    """The top and bottom line of a table where the scan lost them: the lines between
    its columns end there. Without them, the first and the last row would be lost.
    Only where there are lines between the rows, all the way across."""
    missing = []
    for side in ("top", "bottom"):
        for columns in _tables_by_their_column_lines(vertical, side):
            y = median(line[side] for line in columns)
            if _is_outer_line_missing(y, columns, horizontal):
                left, right = columns[0]["x0"], columns[-1]["x0"]
                missing.append(horizontal_line(left, right, y))
    return missing


def _tables_by_their_column_lines(
    vertical: Sequence[RuledLine], side: str
) -> list[list[RuledLine]]:
    long_lines = [line for line in vertical if line["height"] > 6 * WIDEST_GAP]
    return [
        sorted(lines, key=lambda line: line["x0"])
        for lines in group_by_place(long_lines, side)
        if len(lines) >= 3
    ]


def _is_outer_line_missing(
    y: float, columns: Sequence[RuledLine], horizontal: Sequence[RuledLine]
) -> bool:
    left, right = columns[0]["x0"], columns[-1]["x0"]
    top = min(line["top"] for line in columns)
    bottom = max(line["bottom"] for line in columns)
    inside_table = [
        line
        for line in horizontal
        if top - SAME_LINE < line["top"] < bottom + SAME_LINE
        and line["x1"] > left
        and line["x0"] < right
    ]
    row_lines = group_by_place(inside_table, "top")
    tops_of_whole_lines = sorted(
        median(piece["top"] for piece in pieces)
        for pieces in row_lines
        if _length_between(pieces, left, right) > 0.8 * (right - left)
    )
    row_heights = [below - above for above, below in pairwise(tops_of_whole_lines)]
    are_rows_ruled = len(row_heights) >= 3 and (
        len(tops_of_whole_lines) >= 0.8 * len(row_lines)
    )
    if not are_rows_ruled:
        return False
    distance = min(abs(y - top) for top in tops_of_whole_lines)
    return SAME_LINE < distance < 3.5 * median(row_heights)


def _length_between(pieces: Sequence[RuledLine], left: float, right: float) -> float:
    return sum(
        max(0, min(right, piece["x1"]) - max(left, piece["x0"])) for piece in pieces
    )


def _stretched_over_columns(
    pieces: Sequence[RuledLine],
    vertical: Sequence[RuledLine],
    words: Sequence[Word],
) -> list[RuledLine]:
    """A line of a table crosses whole columns. A piece under a single value is only the
    lower side of its digits."""
    y = median(piece["top"] for piece in pieces)
    borders = _column_borders_near(pieces, y, vertical)
    if len(borders) < 3:
        return list(pieces)

    crossed = _crossed_columns(pieces, y, list(pairwise(borders)), words)
    if not crossed:
        return []
    outside = [
        piece
        for piece in pieces
        if piece["x1"] < borders[0] or piece["x0"] > borders[-1]
    ]
    return [*(horizontal_line(left, right, y) for left, right in crossed), *outside]


def _crossed_columns(
    pieces: Sequence[RuledLine],
    y: float,
    columns: Sequence[ColumnRange],
    words: Sequence[Word],
) -> list[ColumnRange]:
    """The columns that the line at ``y`` was drawn across. Empty if it is no line of a table."""
    seen_shares = [
        _length_between(pieces, left, right) / max(1.0, right - left)
        for left, right in columns
    ]
    clearly_seen = sum(share > CLEARLY_SEEN for share in seen_shares)
    is_mostly_seen = clearly_seen >= len(columns) / 2
    if clearly_seen < 2 and not is_mostly_seen:
        return []

    crossed = []
    for column, share in zip(columns, seen_shares, strict=True):
        is_likely = share > FAINTLY_SEEN or _is_hidden_by_values(y, column, words)
        if share > CLEARLY_SEEN or (is_mostly_seen and is_likely):
            crossed.append(column)
    return crossed


def _column_borders_near(
    pieces: Sequence[RuledLine], y: float, vertical: Sequence[RuledLine]
) -> list[float]:
    left = min(piece["x0"] for piece in pieces) - 3 * WIDEST_GAP
    right = max(piece["x1"] for piece in pieces) + 3 * WIDEST_GAP
    return sorted(
        line["x0"]
        for line in vertical
        if line["bottom"] - line["top"] > 3 * WIDEST_GAP
        and line["top"] - WIDEST_GAP < y < line["bottom"] + WIDEST_GAP
        and left < line["x0"] < right
    )


def _is_hidden_by_values(y: float, column: ColumnRange, words: Sequence[Word]) -> bool:
    """Values that touch the line from above and below hide it on a scan. The text of a
    merged cell would be on the line, or on one side of it."""
    left, right = column
    inside = [word for word in words if left < (word["x0"] + word["x1"]) / 2 < right]
    touches_from_above = any(abs(word["bottom"] - y) < 4 for word in inside)
    touches_from_below = any(abs(word["top"] - y) < 4 for word in inside)
    return touches_from_above and touches_from_below
