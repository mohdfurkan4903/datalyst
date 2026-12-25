from collections.abc import Sequence
from itertools import pairwise

from datalyst.pdf.layout.patterns import (
    CONTENTS_HEADING,
    LIST_MARKER,
    SECTION_NUMBER,
    has_amount_after_label,
    looks_like_amount,
)

Cells = Sequence[list[str]]

LONGEST_VALUE = 5
FEWEST_PAGE_NUMBERS = 3


def is_table(cells: Cells, title: str) -> bool:
    return (
        has_enough_full_rows(cells)
        and not _is_prose(cells)
        and not _is_list(cells)
        and not _is_table_of_contents(cells, title)
    )


def has_enough_full_rows(cells: Cells) -> bool:
    is_mostly_text = sum(has_amount_after_label(row) for row in cells) < 3
    full_rows = rows_to_fill = 0
    for row in cells:
        is_full = sum(map(bool, row)) > 1
        # In a table of amounts, a row with nothing but a text only continues the one
        # above.
        only_continues_text = not is_full and not row[0] and not is_mostly_text
        full_rows += is_full
        rows_to_fill += not only_continues_text
    return full_rows >= max(1, rows_to_fill * 0.6)


def _is_prose(cells: Cells) -> bool:
    """Text set in columns lines up like a table, but has sentences in it."""
    values = [value for row in cells for value in row if value]
    sentences = sum(_is_sentence(value) for value in values)
    amounts = sum(looks_like_amount(value) for value in values)
    return sentences > 0.5 * len(values) and amounts < 0.25 * len(values)


def _is_list(cells: Cells) -> bool:
    """Numbered clauses, bullets, and terms with their meaning."""
    filled_rows = [[value for value in row if value] for row in cells]
    first_values = [row[0] if row else "" for row in filled_rows]
    other_values = [value for row in filled_rows for value in row[1:]]
    amounts = sum(looks_like_amount(value) for value in other_values)
    if not other_values or amounts > 0.2 * len(other_values):
        return False
    markers = sum(bool(LIST_MARKER.fullmatch(value)) for value in first_values)
    sentences = sum(_is_sentence(value) for value in other_values)
    has_markers = markers > 0.7 * len(first_values)
    has_two_columns = len(cells[0]) == 2
    if has_two_columns:
        return has_markers or sentences > 0.5 * len(other_values)
    return has_markers and sentences > 0.4 * len(other_values)


def _is_table_of_contents(cells: Cells, title: str) -> bool:
    rows = [" ".join(filter(None, row)) for row in cells]
    if not _end_in_rising_page_numbers(rows):
        return False
    if any(has_amount_after_label(row[:-1]) for row in cells):
        return False
    sections = sum(bool(SECTION_NUMBER.match(f"{row} ")) for row in rows)
    return bool(CONTENTS_HEADING.search(title)) or sections > 0.5 * len(rows)


def _end_in_rising_page_numbers(rows: Sequence[str]) -> bool:
    last_words = [row.split()[-1].strip(".") for row in rows if len(row.split()) > 1]
    # WARNING: isdigit() also accepts the "²" in "40 m ²", which int() refuses.
    page_numbers = [int(word) for word in last_words if word.isdecimal()]
    if len(page_numbers) < max(FEWEST_PAGE_NUMBERS, 0.7 * len(rows)):
        return False
    rising = sum(after >= before for before, after in pairwise(page_numbers))
    return rising >= 0.9 * (len(page_numbers) - 1)


def _is_sentence(value: str) -> bool:
    return len(value.split()) > LONGEST_VALUE
