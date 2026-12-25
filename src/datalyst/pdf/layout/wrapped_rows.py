"""Puts the lines of a text that takes several lines inside its cell back together."""

from collections.abc import Sequence
from dataclasses import dataclass

from datalyst.pdf.layout.patterns import has_amount_after_label
from datalyst.pdf.layout.row_blocks import (
    FEWEST_ROWS,
    Block,
    find_clear_blocks,
    find_first_block_with_amounts,
    guess_blocks,
)
from datalyst.pdf.layout.text_lines import TextLine
from datalyst.pdf.page_content import Cells, Covered, HorizontalRule

UNCLEAR_ROWS = (
    "Some texts take several lines, and nothing on the page shows which row each "
    "line belongs to. Compare them with the page."
)


@dataclass(frozen=True)
class JoinedRows:
    cells: Cells
    covered: Covered
    doubts: list[str]


def join_wrapped_rows(
    lines: Sequence[TextLine],
    cells: Cells,
    covered: Covered,
    rules: Sequence[HorizontalRule],
    fewest_rows: int = FEWEST_ROWS,
) -> JoinedRows:
    """``cells`` and ``covered`` have one row for each line."""
    doubts = []
    blocks = find_clear_blocks(lines, cells, rules, fewest_rows)
    if blocks is None:
        blocks = guess_blocks(lines, cells)
        if _has_unclear_rows(cells):
            doubts.append(UNCLEAR_ROWS)

    first_data = find_first_block_with_amounts(blocks, cells)
    if first_data is None:
        # Without amounts, the first block has the names of the columns.
        first_data = 1
    # Names of columns stay apart: which name covers which others still matters.
    header_lines = [line for block in blocks[:first_data] for line in block]
    joined_cells = [cells[line] for line in header_lines]
    joined_covered = [covered[line] for line in header_lines]
    for block in blocks[first_data:]:
        row = _joined_row(block, cells)
        joined_cells.append(row)
        joined_covered.append(_covered_where_empty(row, covered[block[0]]))
    return JoinedRows(joined_cells, joined_covered, doubts)


def _has_unclear_rows(cells: Cells) -> bool:
    rows_with_amount = sum(has_amount_after_label(row) for row in cells)
    has_text_without_row = any(
        not row[0] and not has_amount_after_label(row) for row in cells[1:]
    )
    return rows_with_amount > 1 and has_text_without_row


def _joined_row(block: Block, cells: Cells) -> list[str]:
    columns = zip(*(cells[line] for line in block), strict=True)
    return [" ".join(filter(None, texts)) for texts in columns]


def _covered_where_empty(row: list[str], sides: list[str | None]) -> list[str | None]:
    return [None if text else side for text, side in zip(row, sides, strict=True)]
