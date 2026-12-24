from collections.abc import Sequence
from itertools import pairwise

from datalyst.pdf.layout.text_lines import TextCell, TextLine, group_into_lines
from datalyst.pdf.page_content import ColumnRange, Word

FEWEST_WORDS_IN_TEXT = 4
FEWEST_LINES = 8


def split_article_columns(lines: Sequence[TextLine]) -> list[Sequence[TextLine]]:
    """The lines of each column of an article. Side by side, they would look like the rows
    of a table."""
    columns = _find_article_columns(lines)
    widths = [right - left for left, right in columns]
    if len(columns) < 2 or min(widths) < 0.5 * max(widths):
        return [lines]

    gutters = [(left[1] + right[0]) / 2 for left, right in pairwise(columns)]
    words_of_columns: list[list[Word]] = [[] for _ in columns]
    words_across: list[Word] = []
    for line in lines:
        if _crosses_a_gutter(line, gutters):
            words_across += line.words
            continue
        for cell in line.cells:
            column = sum(cell.x0 >= gutter - 3 for gutter in gutters)
            words_of_columns[column] += cell.words
    return [
        group_into_lines(words) for words in [*words_of_columns, words_across] if words
    ]


def _find_article_columns(lines: Sequence[TextLine]) -> list[ColumnRange]:
    columns: list[ColumnRange] = []
    for texts in _texts_with_same_start(lines):
        left, right = texts[0].x0, _largest_without_outliers(texts)
        overlaps_last_column = bool(columns) and left < columns[-1][1]
        if len(texts) >= FEWEST_LINES and not overlaps_last_column:
            columns.append((left, right))
    return columns


def _texts_with_same_start(lines: Sequence[TextLine]) -> list[list[TextCell]]:
    groups: list[list[TextCell]] = []
    cells = [cell for line in lines for cell in line.cells]
    for cell in sorted(cells, key=lambda cell: cell.x0):
        if len(cell.text.split()) < FEWEST_WORDS_IN_TEXT:
            continue
        if groups and cell.x0 - groups[-1][0].x0 < 6:
            groups[-1].append(cell)
        else:
            groups.append([cell])
    return groups


def _largest_without_outliers(texts: Sequence[TextCell]) -> float:
    ends = sorted(text.x1 for text in texts)
    return ends[int(0.9 * (len(ends) - 1))]


def _crosses_a_gutter(line: TextLine, gutters: Sequence[float]) -> bool:
    return any(
        cell.x0 < gutter - 3 and cell.x1 > gutter + 3
        for cell in line.cells
        for gutter in gutters
    )
