from collections.abc import Sequence

from datalyst.pdf.geometry import is_box_inside, is_word_inside
from datalyst.pdf.layout.patterns import looks_like_amount
from datalyst.pdf.layout.text_lines import group_into_lines
from datalyst.pdf.layout.wrapped_rows import join_wrapped_rows
from datalyst.pdf.page_content import ABOVE, LEFT, Grid, PageContent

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
    cells: list[list[str]] = []
    covered: list[list[str | None]] = []
    doubts: list[str] = []
    for row, row_texts in zip(table.rows, texts, strict=True):
        if _has_values_under_each_other(row_texts):
            rows = _rows_inside(page, row, doubts)
            cells += rows
            covered += [[None] * width for _ in rows]
        else:
            cells.append([" ".join((text or "").split()) for text in row_texts])
            covered.append(
                [
                    None if box else _merged_from(table, row, column)
                    for column, box in enumerate(row.cells)
                ]
            )

    values = sum(bool(value) for row in cells for value in row)
    filled_columns = sum(any(column) for column in zip(*cells, strict=True))
    is_frame_or_chart = (
        filled_columns < 2 or values < SMALLEST_FILLED_SHARE * len(cells) * width
    )
    if is_frame_or_chart:
        return None
    left, _, right, _ = table.bbox
    is_too_small = len(cells) < 2 or values < FEWEST_VALUES
    return Grid(
        page.number,
        cells,
        covered,
        left,
        right,
        doubts=doubts,
        is_too_small=is_too_small,
    )


def _has_values_under_each_other(row_texts: Sequence[str | None]) -> bool:
    """Some tables have lines between their columns only: a drawn row then holds many
    rows. Wrapped text also has several lines, but they are not amounts."""
    for text in row_texts:
        lines = (text or "").split("\n")
        amounts = sum(looks_like_amount(line) for line in lines)
        if len(lines) > 1 and amounts > 0.6 * len(lines):
            return True
    return False


def _rows_inside(page: PageContent, row, doubts: list[str]) -> list[list[str]]:
    boxes = row.cells
    words = [
        word
        for word in page.words
        if any(box and is_word_inside(word, box) for box in boxes)
    ]
    lines = group_into_lines(words)
    cells = [
        [
            " ".join(
                word["text"] for word in line.words if box and is_word_inside(word, box)
            )
            for box in boxes
        ]
        for line in lines
    ]
    covered: list[list[str | None]] = [[None] * len(boxes) for _ in cells]
    joined_cells, _ = join_wrapped_rows(
        lines, cells, covered, page.horizontal_rules, doubts
    )
    return joined_cells


def _merged_from(table, row, column: int) -> str | None:
    """The side from which a merged cell covers this place, if one does."""
    boxes = [
        other.cells[column]
        for other in table.rows
        if column < len(other.cells) and other.cells[column]
    ]
    if not boxes:
        return LEFT
    _, row_top, _, row_bottom = row.bbox
    next_row_top = min(
        (other.bbox[1] for other in table.rows if other.bbox[1] > row_top + 1),
        default=row_bottom,
    )
    x = (min(box[0] for box in boxes) + min(box[2] for box in boxes)) / 2
    y = (row_top + min(row_bottom, next_row_top)) / 2
    for left, top, right, bottom in table.cells:
        if left <= x <= right and top <= y <= bottom:
            return LEFT if top >= row_top - 1 else ABOVE
    return None
