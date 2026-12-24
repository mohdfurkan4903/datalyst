from collections.abc import Sequence
from itertools import pairwise

import numpy as np
from pdfplumber.table import (
    Table,
    cells_to_tables,
    edges_to_intersections,
    intersections_to_cells,
    merge_edges,
)

from datalyst.pdf.geometry import is_word_inside
from datalyst.pdf.layout.horizontal_rules import find_horizontal_rules
from datalyst.pdf.layout.ruled_tables import add_ruled_table
from datalyst.pdf.page_content import Box, PageContent, Word
from datalyst.pdf.scan.line_detection import detect_ruled_lines
from datalyst.pdf.scan.line_repair import repair_ruled_lines
from datalyst.pdf.scan.page_leveler import PageLeveler
from datalyst.pdf.scan.ruled_line import RuledLine, is_vertical

SNAP_DISTANCE = 5
JOIN_DISTANCE = 6


def add_ruled_tables(
    page: PageContent, image: np.ndarray, leveler: PageLeveler, pixels_per_point: float
) -> None:
    detected = detect_ruled_lines(image, page.words, leveler, pixels_per_point)
    lines = repair_ruled_lines(detected, page.words)
    page.horizontal_rules = find_horizontal_rules(lines)
    lines = merge_edges(
        lines, SNAP_DISTANCE, SNAP_DISTANCE, JOIN_DISTANCE, JOIN_DISTANCE
    )
    for table in _tables_between(lines):
        # A box that misses part of the table is worse than none: without it, the rows
        # and columns are found by the places of the texts.
        is_incomplete = _has_text_beside(table.bbox, page.words) or is_only_the_header(
            table.bbox, lines
        )
        if not is_incomplete:
            add_ruled_table(page, table, _texts_of_cells(table, page.words))


def _tables_between(lines: Sequence[RuledLine]) -> list[Table]:
    corners = edges_to_intersections(lines, JOIN_DISTANCE, JOIN_DISTANCE)
    cells = intersections_to_cells(corners)
    return [Table(None, boxes) for boxes in cells_to_tables(cells)] if cells else []


def _has_text_beside(box: Box, words: Sequence[Word]) -> bool:
    left, top, right, bottom = box
    level_with_box = [
        word for word in words if top < (word["top"] + word["bottom"]) / 2 < bottom
    ]
    beside = [
        word
        for word in level_with_box
        if (word["x0"] + word["x1"]) / 2 < left or word["x0"] > right
    ]
    return len(beside) > 0.15 * len(level_with_box)


def is_only_the_header(box: Box, lines: Sequence[RuledLine]) -> bool:
    """The lines between the columns run on far below the box: the table has no lines
    between its rows, and the box holds only the names of its columns."""
    left, top, right, bottom = box
    column_lines = [
        line
        for line in lines
        if is_vertical(line)
        and left - 4 < line["x0"] < right + 4
        and line["top"] < bottom - 4
        and line["bottom"] > top + 4
    ]
    running_on = [
        line for line in column_lines if line["bottom"] - bottom > 2 * (bottom - top)
    ]
    return len(running_on) >= 3 and len(running_on) > 0.6 * len(column_lines)


def _texts_of_cells(table: Table, words: Sequence[Word]) -> list[list[str | None]]:
    return [
        [
            None
            if box is None
            else _text_in_lines([word for word in words if is_word_inside(word, box)])
            for box in row.cells
        ]
        for row in table.rows
    ]


def _text_in_lines(words: Sequence[Word]) -> str:
    if not words:
        return ""
    first, *_ = ordered = sorted(words, key=lambda word: word["top"] + word["bottom"])
    lines = [[first]]
    for before, word in pairwise(ordered):
        if _is_on_next_line(before, word):
            lines.append([])
        lines[-1].append(word)
    return "\n".join(
        " ".join(word["text"] for word in sorted(line, key=lambda word: word["x0"]))
        for line in lines
    )


def _is_on_next_line(before: Word, word: Word) -> bool:
    height = min(before["bottom"] - before["top"], word["bottom"] - word["top"])
    distance = (word["top"] + word["bottom"] - before["top"] - before["bottom"]) / 2
    return distance > 0.5 * height
