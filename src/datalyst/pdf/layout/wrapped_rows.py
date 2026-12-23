"""Puts the lines of a text that takes several lines inside its cell back together.

A block is the list of line numbers that make up one row of the table."""

from collections.abc import Sequence
from itertools import pairwise
from statistics import median

from datalyst.pdf.layout.patterns import has_amount_after_label, looks_like_amount
from datalyst.pdf.layout.text_lines import TextLine
from datalyst.pdf.page_content import HorizontalRule

Block = list[int]
Cells = list[list[str]]
Covered = list[list[str | None]]

FEWEST_ROWS = 3
UNCLEAR_ROWS = (
    "Some texts take several lines, and nothing on the page shows which row each "
    "line belongs to. Compare them with the page."
)


def join_wrapped_rows(
    lines: Sequence[TextLine],
    cells: Cells,
    covered: Covered,
    rules: Sequence[HorizontalRule],
    doubts: list[str],
    fewest_rows: int = FEWEST_ROWS,
) -> tuple[Cells, Covered]:
    blocks = _blocks_between_rules(lines, rules, fewest_rows)
    if blocks is None or not _is_one_row_each(blocks, cells):
        blocks = _blocks_by_spacing(lines, fewest_rows)
    if blocks is None or not _is_one_row_each(blocks, cells):
        blocks = _blocks_by_empty_cells(lines, cells)
        if _has_unclear_rows(cells):
            doubts.append(UNCLEAR_ROWS)

    first_data = _first_block_with_amounts(blocks, cells)
    joined_cells: Cells = []
    joined_covered: Covered = []
    for block in blocks[:first_data]:
        # Names of columns stay apart: which name covers which others still matters.
        joined_cells += [cells[line] for line in block]
        joined_covered += [covered[line] for line in block]
    for block in blocks[first_data:]:
        columns = zip(*(cells[line] for line in block), strict=True)
        row = [" ".join(filter(None, texts)) for texts in columns]
        joined_cells.append(row)
        joined_covered.append(
            [
                None if text else side
                for text, side in zip(row, covered[block[0]], strict=True)
            ]
        )
    return joined_cells, joined_covered


def _has_unclear_rows(cells: Cells) -> bool:
    rows_with_amount = sum(has_amount_after_label(row) for row in cells)
    return rows_with_amount > 1 and any(
        not row[0] and not has_amount_after_label(row) for row in cells[1:]
    )


def _first_block_with_amounts(blocks: Sequence[Block], cells: Cells) -> int:
    """In a table without amounts, the first block has the names of the columns."""
    for i, block in enumerate(blocks):
        if any(has_amount_after_label(cells[line]) for line in block):
            return i
    return 1


def _blocks_between_rules(
    lines: Sequence[TextLine], rules: Sequence[HorizontalRule], fewest_rows: int
) -> list[Block] | None:
    left = min(cell.x0 for line in lines for cell in line.cells)
    right = max(cell.x1 for line in lines for cell in line.cells)
    wide_rules = [
        y
        for x0, x1, y in rules
        if min(x1, right) - max(x0, left) > 0.8 * (right - left)
    ]
    starts_row = []
    for before, line in pairwise(lines):
        middle_before = (before.top + before.bottom) / 2
        middle = (line.top + line.bottom) / 2
        starts_row.append(any(middle_before < y < middle for y in wide_rules))
    return _blocks_if_enough(starts_row, fewest_rows)


def _blocks_by_spacing(
    lines: Sequence[TextLine], fewest_rows: int
) -> list[Block] | None:
    """Lines close together are one row, if there is clearly more space between rows."""
    gaps = [below.top - above.bottom for above, below in pairwise(lines)]
    ordered = sorted(max(0.0, gap) for gap in gaps)
    height = median(line.height for line in lines)
    largest_jump, widest_gap_in_row = max(
        ((wide - narrow, (narrow + wide) / 2) for narrow, wide in pairwise(ordered)),
        default=(0, 0),
    )
    if largest_jump < 0.25 * height:
        is_one_row = fewest_rows == 1 and bool(ordered) and ordered[-1] < 0.35 * height
        return [list(range(len(lines)))] if is_one_row else None
    return _blocks_if_enough([gap > widest_gap_in_row for gap in gaps], fewest_rows)


def _blocks_by_empty_cells(lines: Sequence[TextLine], cells: Cells) -> list[Block]:
    """A line with nothing but a text below another text belongs to the row above."""
    blocks: list[Block] = [[0]]
    for i in range(1, len(cells)):
        is_close = lines[i].top - lines[i - 1].bottom < lines[i].height
        if is_close and _continues_text(cells[blocks[-1][0]], cells[i]):
            blocks[-1].append(i)
        else:
            blocks.append([i])
    return blocks


def _continues_text(row: list[str], next_line: list[str]) -> bool:
    filled = [column for column, value in enumerate(next_line) if value]
    if len(next_line) <= 2 or len(filled) != 1 or filled[0] == 0:
        return False
    text_above, text = row[filled[0]], next_line[filled[0]]
    return (
        bool(row[0] and text_above)
        and not looks_like_amount(text_above)
        and not looks_like_amount(text)
        and has_amount_after_label(row)
    )


def _blocks_if_enough(
    starts_row: Sequence[bool], fewest_rows: int
) -> list[Block] | None:
    """``starts_row`` says it of every line but the first."""
    blocks: list[Block] = [[0]]
    for line, starts in enumerate(starts_row, 1):
        if starts:
            blocks.append([line])
        else:
            blocks[-1].append(line)
    return blocks if len(blocks) >= max(2, fewest_rows) else None


def _is_one_row_each(blocks: Sequence[Block], cells: Cells) -> bool:
    """False if a block has two rows in it, such as two amounts under each other."""
    if all(len(block) == 1 for block in blocks):
        return False
    is_table_of_texts = not any(
        looks_like_amount(value) for row in cells for value in row[1:]
    )
    is_below_header = False
    for block in blocks:
        rows = [cells[line] for line in block]
        rows_with_amount = sum(has_amount_after_label(row) for row in rows)
        if rows_with_amount > 1:
            return False
        is_below_header = is_below_header or rows_with_amount > 0
        if (is_below_header or is_table_of_texts) and _has_two_labels(rows):
            return False
    return True


def _has_two_labels(rows: Cells) -> bool:
    has_two_columns = len(rows[0]) == 2
    labelled = [row for row in rows if row[0] and (has_two_columns or any(row[1:]))]
    return len(labelled) > 1
