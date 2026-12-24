"""Finds where the text of each page starts and ends. The title, date and page number
that are printed on every page would otherwise become rows of a table."""

import re
from collections import Counter
from collections.abc import Sequence
from itertools import pairwise
from math import inf
from statistics import median

from datalyst.pdf.geometry import ranges_overlap
from datalyst.pdf.layout.patterns import ROMAN_NUMERAL
from datalyst.pdf.layout.text_lines import TextLine, group_into_lines
from datalyst.pdf.page_content import PageContent

MOST_REPEATED_LINES = 5
EDGE_SHARE = 0.15


def find_page_bodies(pages: Sequence[PageContent]) -> list[tuple[float, float]]:
    """The top and bottom of each page's own text."""
    lines_of_pages = [group_into_lines(page.words) for page in pages]
    tops = [
        repeated[-1].bottom if repeated else -inf
        for repeated in _repeated_lines(pages, lines_of_pages, from_top=True)
    ]
    bottoms = [
        repeated[-1].top if repeated else inf
        for repeated in _repeated_lines(pages, lines_of_pages, from_top=False)
    ]
    return list(zip(tops, bottoms, strict=True))


def _repeated_lines(
    pages: Sequence[PageContent],
    lines_of_pages: Sequence[Sequence[TextLine]],
    from_top: bool,
) -> list[list[TextLine]]:
    """The lines of each page that others have too, from the edge of the page inwards."""
    edges = [
        _lines_at_edge(lines, page.height, from_top)
        for lines, page in zip(lines_of_pages, pages, strict=True)
    ]
    pages_with_text = Counter(
        text for edge in edges for text in {t for line in edge for t in _texts_of(line)}
    )
    repeated_before: set[str] = set()
    repeated_of_pages = []
    for lines, edge in zip(lines_of_pages, edges, strict=True):
        repeated = [line for line in edge if _is_on_other_pages(line, pages_with_text)]
        while repeated and _belongs_to_table(
            repeated[-1], repeated, edge, lines, repeated_before, from_top
        ):
            repeated.pop()
        repeated_before |= {_text_without_numbering(line) for line in repeated}
        repeated_of_pages.append(repeated)
    return repeated_of_pages


def _lines_at_edge(
    lines: Sequence[TextLine], page_height: float, from_top: bool
) -> list[TextLine]:
    if from_top:
        return [
            line
            for line in lines[:MOST_REPEATED_LINES]
            if line.bottom < EDGE_SHARE * page_height
        ]
    return [
        line
        for line in reversed(lines[-MOST_REPEATED_LINES:])
        if line.top > (1 - EDGE_SHARE) * page_height
    ]


def _texts_of(line: TextLine) -> list[str]:
    """The whole line, then each value in it: on a tilted scan, the values of one line can
    be on two."""
    values = [re.sub(r"[^\w]+", "", cell.text.lower()) or "-" for cell in line.cells]
    return [_text_without_numbering(line), *values]


def _text_without_numbering(line: TextLine) -> str:
    """The same for "Page 3 of 7" and "Page 4 of 7"."""
    words = line.text.lower().split()
    if len(words) > 1:
        first, *middle, last = words
        words = [
            *([] if _is_page_number(first) else [first]),
            *middle,
            *([] if _is_page_number(last) else [last]),
        ]
    text = " ".join(words) or "#"
    # WARNING: "Rent 300" and "Rent 700" are different rows. They have two cells.
    if len(line.cells) == 1:
        text = re.sub(r"\d+", "#", text)
    return re.sub(r"[^\w#]+", "", text)


def _is_page_number(word: str) -> bool:
    return bool(ROMAN_NUMERAL.fullmatch(word)) or word.strip("-–—|").isdigit()


def _is_on_other_pages(line: TextLine, pages_with_text: Counter[str]) -> bool:
    whole, *values = _texts_of(line)
    return pages_with_text[whole] > 1 or all(
        pages_with_text[value] > 1 for value in values
    )


def _belongs_to_table(
    line: TextLine,
    repeated: Sequence[TextLine],
    edge: Sequence[TextLine],
    lines: Sequence[TextLine],
    repeated_before: set[str],
    from_top: bool,
) -> bool:
    return (
        _is_table_header(line, lines, repeated_before)
        or not _has_space_inside(line, lines, from_top)
        or _would_cut_off_rows(line, repeated, edge)
    )


def _is_table_header(
    line: TextLine, lines: Sequence[TextLine], repeated_before: set[str]
) -> bool:
    """Names of columns are repeated too, but stand right above the first row."""
    if len(line.cells) < 2 or _text_without_numbering(line) in repeated_before:
        return False
    below = lines[lines.index(line) + 1 :]
    if not below:
        return False
    if below[0].top - line.bottom > max(line.height, 1.6 * _usual_gap(below[:6])):
        return False
    cells_below = [cell for row in below[:3] for cell in row.cells]
    above_a_value = sum(
        any(ranges_overlap(name.x0, name.x1, cell.x0, cell.x1) for cell in cells_below)
        for name in line.cells
    )
    return above_a_value >= max(2, 0.6 * len(line.cells))


def _has_space_inside(
    line: TextLine, lines: Sequence[TextLine], from_top: bool
) -> bool:
    """Whether the line stands clearly apart from the page's own text."""
    at = lines.index(line)
    inner = lines[at + 1 : at + 8] if from_top else lines[max(0, at - 7) : at]
    if not inner:
        return True
    gap = inner[0].top - line.bottom if from_top else line.top - inner[-1].bottom
    usual = _usual_gap(inner, widest=3 * line.height)
    return gap > max(0.8 * line.height, 1.3 * usual)


def _would_cut_off_rows(
    line: TextLine, repeated: Sequence[TextLine], edge: Sequence[TextLine]
) -> bool:
    """Whether rows of a table are nearer to the edge than the repeated line: then only a
    word in them happens to be on two pages."""
    cut_off = [other for other in edge[: edge.index(line)] if other not in repeated]
    return len(cut_off) > 2 or any(len(other.cells) > 3 for other in cut_off)


def _usual_gap(lines: Sequence[TextLine], widest: float = inf) -> float:
    gaps = [below.top - above.bottom for above, below in pairwise(lines)]
    gaps = [gap for gap in gaps if gap < widest]
    return median(gaps) if gaps else 0
