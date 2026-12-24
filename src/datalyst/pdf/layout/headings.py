from collections.abc import Sequence

from datalyst.pdf.layout.patterns import AMOUNT_UNIT
from datalyst.pdf.layout.text_lines import TextLine

MOST_HEADING_LINES = 3
MOST_HEADING_WORDS = 12
MOST_UNIT_LINES = 4
MOST_UNIT_WORDS = 10


def find_title(lines: Sequence[TextLine], table_top: float) -> str:
    # The largest letters are the title. "As at 31 March" below it is not.
    headings = find_headings(lines, table_top)
    largest = max(headings, key=lambda line: line.height, default=None)
    return largest.text if largest else ""


def find_headings(lines: Sequence[TextLine], table_top: float) -> list[TextLine]:
    """The nearest first."""
    headings: list[TextLine] = []
    for line in _lines_above(lines, table_top, MOST_HEADING_LINES):
        if (
            table_top - line.bottom > 3 * line.height
            or len(line.cells) != 1
            or len(line.text.split()) > MOST_HEADING_WORDS
            or line.text[-1] in ".;,"
        ):
            break
        headings.append(line)
        table_top = line.top
    return headings


def find_amount_unit(lines: Sequence[TextLine], table_top: float) -> str:
    for line in _lines_above(lines, table_top, MOST_UNIT_LINES):
        if table_top - line.bottom > 5 * line.height:
            break
        for cell in line.cells:
            if AMOUNT_UNIT.search(cell.text) and len(cell.words) <= MOST_UNIT_WORDS:
                return cell.text.strip("()[] ")
        table_top = line.top
    return ""


def _lines_above(
    lines: Sequence[TextLine], table_top: float, most: int
) -> list[TextLine]:
    """The nearest first."""
    above = [line for line in lines if line.bottom <= table_top + 1]
    return above[-most:][::-1]
