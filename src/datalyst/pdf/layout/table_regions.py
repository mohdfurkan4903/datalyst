from collections.abc import Sequence
from statistics import median

from datalyst.pdf.layout.patterns import DIGIT
from datalyst.pdf.layout.text_lines import TextLine

FEWEST_ROWS = 3
MOST_SINGLE_LINES = 1
LINES_TO_LEARN_FROM = 40
WIDEST_GAP = 2.6


def find_table_regions(lines: Sequence[TextLine]) -> list[Sequence[TextLine]]:
    """Runs of lines with two values or more. A heading may stand between them, and so
    may the rest of a text that takes several lines."""
    regions = []
    first_free_line = start = 0
    while start < len(lines):
        if len(lines[start].cells) < 2:
            start += 1
            continue
        column_starts = [
            cell.x0
            for line in lines[start : start + LINES_TO_LEARN_FROM]
            for cell in line.cells[1:]
        ]
        end = _end_of_region(lines, start, column_starts)
        rows = [line for line in lines[start:end] if len(line.cells) >= 2]
        if len(rows) >= FEWEST_ROWS:
            top = _with_text_above(lines, start, first_free_line, column_starts)
            regions.append(lines[top:end])
            first_free_line = end
        start = end
    return regions


def _end_of_region(
    lines: Sequence[TextLine], start: int, column_starts: Sequence[float]
) -> int:
    end = start + 1
    single_lines_in_a_row = 0
    for i in range(start + 1, len(lines)):
        before, line = lines[i - 1], lines[i]
        if line.top - before.bottom > WIDEST_GAP * max(line.height, before.height):
            break
        continues_text = _starts_at_a_column(line, column_starts)
        if not continues_text and _starts_new_table(lines, start, i):
            break
        if len(line.cells) >= 2 or continues_text:
            end, single_lines_in_a_row = i + 1, 0
        else:
            single_lines_in_a_row += 1
        if single_lines_in_a_row > MOST_SINGLE_LINES:
            break
    return end


def _with_text_above(
    lines: Sequence[TextLine],
    start: int,
    first_free_line: int,
    column_starts: Sequence[float],
) -> int:
    """The text of a cell can start above the rest of its row."""
    while start > first_free_line:
        above, line = lines[start - 1], lines[start]
        is_close = line.top - above.bottom < 0.4 * line.height
        if not is_close or not _starts_at_a_column(above, column_starts):
            break
        start -= 1
    return start


def _starts_at_a_column(line: TextLine, column_starts: Sequence[float]) -> bool:
    return len(line.cells) == 1 and any(
        abs(line.cells[0].x0 - x) < 3 for x in column_starts
    )


def _starts_new_table(lines: Sequence[TextLine], start: int, at: int) -> bool:
    """Whether the heading at ``at`` is set larger than the rows from ``start``, or has
    names of columns below it."""
    heading = lines[at]
    if len(heading.cells) > 1:
        return False
    if heading.height > 1.15 * median(line.height for line in lines[start:at]):
        return True
    if at + 1 == len(lines) or at - start < 3:
        return False
    before, after = lines[at - 1], lines[at + 1]
    return len(after.cells) > 1 and _has_digits(before) and not _has_digits(after)


def _has_digits(line: TextLine) -> bool:
    return any(DIGIT.search(cell.text) for cell in line.cells)
