from collections.abc import Sequence

from datalyst.pdf.geometry import is_box_inside, is_inside, is_word_inside
from datalyst.pdf.layout.patterns import looks_like_amount
from datalyst.pdf.layout.text_lines import TextLine, group_into_lines
from datalyst.pdf.layout.wrapped_rows import JoinedRows, join_wrapped_rows
from datalyst.pdf.page_content import (
    ABOVE,
    LEFT,
    Box,
    Cells,
    Covered,
    Grid,
    PageContent,
)

FEWEST_VALUES = 4
SMALLEST_FILLED_SHARE = 0.2


def add_ruled_table(page: PageContent, table, texts: Sequence[Sequence]) -> None:
    """``table`` is a pdfplumber table, and ``texts`` what stands in each cell."""
    if any(is_box_inside(table.bbox, box) for box in page.ruled_boxes):
        return
    if grid := _ruled_grid(page, table, texts):
        page.ruled_grids.append(grid)
        page.ruled_boxes.append(table.bbox)


def _ruled_grid(page: PageContent, table, texts: Sequence[Sequence]) -> Grid | None:
    width = max((len(row_texts) for row_texts in texts), default=0)
    if width < 2:
        return None
    cells: Cells = []
    covered: Covered = []
    doubts: list[str] = []
    for row, row_texts in zip(table.rows, texts, strict=True):
        inside = None
        if _has_values_under_each_other(row_texts):
            inside = _rows_inside(page, row)
        if inside:
            cells += inside.cells
            covered += inside.covered
            doubts += inside.doubts
        else:
            cells.append([" ".join((text or "").split()) for text in row_texts])
            covered.append(_covered_places(table, row))

    if _is_frame_or_chart(cells, width):
        return None
    left, _, right, _ = table.bbox
    return Grid(
        page.number,
        cells,
        covered,
        left,
        right,
        doubts=doubts,
        is_too_small=len(cells) < 2 or _count_values(cells) < FEWEST_VALUES,
    )


def _is_frame_or_chart(cells: Cells, width: int) -> bool:
    filled_columns = sum(any(column) for column in zip(*cells, strict=True))
    places = len(cells) * width
    return filled_columns < 2 or _count_values(cells) < SMALLEST_FILLED_SHARE * places


def _count_values(cells: Cells) -> int:
    return sum(bool(value) for row in cells for value in row)


def _has_values_under_each_other(row_texts: Sequence[str | None]) -> bool:
    """Some tables have lines between their columns only: a drawn row then holds many
    rows. Wrapped text also has several lines, but they are not amounts."""
    for text in row_texts:
        lines = (text or "").split("\n")
        amounts = sum(looks_like_amount(line) for line in lines)
        if len(lines) > 1 and amounts > 0.6 * len(lines):
            return True
    return False


def _rows_inside(page: PageContent, drawn_row) -> JoinedRows | None:
    """None if no word is clearly inside the row, only on its edges."""
    boxes = drawn_row.cells
    words = [
        word
        for word in page.words
        if any(box and is_word_inside(word, box) for box in boxes)
    ]
    lines = group_into_lines(words)
    if not lines:
        return None
    cells = [[_text_inside(line, box) for box in boxes] for line in lines]
    nothing_covered: Covered = [[None] * len(boxes) for _ in lines]
    return join_wrapped_rows(lines, cells, nothing_covered, page.horizontal_rules)


def _text_inside(line: TextLine, box: Box | None) -> str:
    if box is None:
        return ""
    return " ".join(word["text"] for word in line.words if is_word_inside(word, box))


def _covered_places(table, row) -> list[str | None]:
    """For each place in the row, the side from which a merged cell covers it."""
    return [
        None if box else _side_of_merged_cell(table, row, column)
        for column, box in enumerate(row.cells)
    ]


def _side_of_merged_cell(table, row, column: int) -> str | None:
    boxes_in_column = [
        other.cells[column]
        for other in table.rows
        if column < len(other.cells) and other.cells[column]
    ]
    if not boxes_in_column:
        return LEFT
    column_left = min(left for left, _, _, _ in boxes_in_column)
    column_right = min(right for _, _, right, _ in boxes_in_column)
    _, row_top, _, row_bottom = row.bbox
    # A merged cell can make the box of its row reach over the rows below.
    tops_below = [other.bbox[1] for other in table.rows if other.bbox[1] > row_top + 1]
    row_bottom = min([row_bottom, *tops_below])

    middle = ((column_left + column_right) / 2, (row_top + row_bottom) / 2)
    for cell in table.cells:
        if is_inside(middle, cell):
            _, cell_top, _, _ = cell
            return LEFT if cell_top >= row_top - 1 else ABOVE
    return None
