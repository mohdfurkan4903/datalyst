"""Finds which lines of a text make up one row of a table.

A block is the list of line numbers of one row. ``cells`` holds the values of each line."""

from collections.abc import Sequence
from itertools import pairwise
from statistics import median

from datalyst.pdf.layout.patterns import has_amount_after_label, looks_like_amount
from datalyst.pdf.layout.text_lines import TextLine
from datalyst.pdf.page_content import Cells, HorizontalRule

Block = list[int]

FEWEST_ROWS = 3


def find_clear_blocks(
    lines: Sequence[TextLine],
    cells: Cells,
    rules: Sequence[HorizontalRule],
    fewest_rows: int,
) -> list[Block] | None:
    """The blocks that rules or white space show. None if neither does so clearly."""
    blocks = _blocks_between_rules(lines, rules, fewest_rows)
    if blocks and _have_one_row_each(blocks, cells):
        return blocks
    blocks = _blocks_by_spacing(lines, fewest_rows)
    if blocks and _have_one_row_each(blocks, cells):
        return blocks
    return None


def guess_blocks(lines: Sequence[TextLine], cells: Cells) -> list[Block]:
    """A line with nothing but a text below another text belongs to the row above."""
    blocks: list[Block] = [[0]]
    for line in range(1, len(cells)):
        first_line_of_row = blocks[-1][0]
        is_close = lines[line].top - lines[line - 1].bottom < lines[line].height
        if is_close and _continues_text(cells[first_line_of_row], cells[line]):
            blocks[-1].append(line)
        else:
            blocks.append([line])
    return blocks


def find_first_block_with_amounts(blocks: Sequence[Block], cells: Cells) -> int | None:
    for i, block in enumerate(blocks):
        if any(has_amount_after_label(cells[line]) for line in block):
            return i
    return None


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
    middles = [(line.top + line.bottom) / 2 for line in lines]
    has_rule_above = [
        any(before < y < middle for y in wide_rules)
        for before, middle in pairwise(middles)
    ]
    return _blocks_if_enough(has_rule_above, fewest_rows)


def _blocks_by_spacing(
    lines: Sequence[TextLine], fewest_rows: int
) -> list[Block] | None:
    """Lines close together are one row, if there is clearly more space between rows."""
    height = median(line.height for line in lines)
    gaps = [below.top - above.bottom for above, below in pairwise(lines)]
    jump, middle_of_jump = _largest_jump(gaps)
    if jump >= 0.25 * height:
        return _blocks_if_enough([gap > middle_of_jump for gap in gaps], fewest_rows)

    is_one_row = fewest_rows == 1 and bool(gaps) and max(0.0, *gaps) < 0.35 * height
    return [list(range(len(lines)))] if is_one_row else None


def _largest_jump(gaps: Sequence[float]) -> tuple[float, float]:
    """The largest difference between a gap and the next wider one, and the middle
    between those two."""
    ordered = sorted(max(0.0, gap) for gap in gaps)
    return max(
        ((wide - narrow, (narrow + wide) / 2) for narrow, wide in pairwise(ordered)),
        default=(0, 0),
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


def _have_one_row_each(blocks: Sequence[Block], cells: Cells) -> bool:
    """False if a block has two rows in it, such as two amounts under each other. Also
    false if every line is a block of its own: then nothing was put together."""
    if all(len(block) == 1 for block in blocks):
        return False
    rows_of_blocks = [[cells[line] for line in block] for block in blocks]
    if any(sum(map(has_amount_after_label, rows)) > 1 for rows in rows_of_blocks):
        return False
    first_data = _first_block_below_header(blocks, cells)
    return not any(map(_has_two_labels, rows_of_blocks[first_data:]))


def _first_block_below_header(blocks: Sequence[Block], cells: Cells) -> int:
    """In a table of texts, nothing shows where the header ends: every block counts."""
    is_table_of_texts = not any(
        looks_like_amount(value) for row in cells for value in row[1:]
    )
    if is_table_of_texts:
        return 0
    first_with_amounts = find_first_block_with_amounts(blocks, cells)
    return len(blocks) if first_with_amounts is None else first_with_amounts


def _has_two_labels(rows: Cells) -> bool:
    has_two_columns = len(rows[0]) == 2
    labelled = [row for row in rows if row[0] and (has_two_columns or any(row[1:]))]
    return len(labelled) > 1
