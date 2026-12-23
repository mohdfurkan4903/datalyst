import re

from datalyst.pdf.drafts.amounts import is_amount
from datalyst.pdf.drafts.open_table import Rows
from datalyst.pdf.layout.patterns import YEAR
from datalyst.pdf.page_content import LEFT

Covered = list[list[str | None]]

MOST_HEADER_ROWS = 4
ROWS_THAT_SHOW_DATES = 3
_DATE_OR_TIME = re.compile(
    r"\d{1,4}[/.-]\d{1,2}([/.-]\d{2,4})?|\d{1,2}:\d{2}(:\d{2})?\s?([ap]\.?m\.?)?",
    re.IGNORECASE,
)


def count_header_rows(rows: Rows, covered: Covered) -> int:
    if _has_amounts(rows[0]) or _starts_with_dates(rows):
        return 0
    header_rows = 1
    has_every_name = _names_every_column(rows[0])
    for row, sides in zip(rows[1:], covered[1:], strict=True):
        label, *others = row
        is_group_heading = bool(label) and not any(others) and LEFT not in sides
        starts_data = has_every_name and (bool(label) or all(others))
        if (
            header_rows == MOST_HEADER_ROWS
            or _has_amounts(row)
            or is_group_heading
            or starts_data
        ):
            break
        header_rows += 1
        has_every_name = has_every_name or _names_every_column(row)

    if header_rows == len(rows):
        return 1
    # In a table of texts without a full row of names, nothing shows where names end.
    is_unclear = not has_every_name and not any(map(_has_amounts, rows))
    return 1 if is_unclear else header_rows


def column_titles(header: Rows, covered: Covered, width: int) -> list[str]:
    """One title for each column, with the names above it that cover several columns."""
    names_of_columns: list[list[str]] = [[] for _ in range(width)]
    for row, sides in zip(header, covered, strict=True):
        for column, names in enumerate(names_of_columns):
            name = _name_over(column, row, sides)
            if name and name not in names:
                names.append(name)
    return [" ".join(names) for names in names_of_columns]


def _name_over(column: int, row: list[str], sides: list[str | None]) -> str:
    while column and not row[column] and sides[column] == LEFT:
        column -= 1
    return row[column]


def _names_every_column(row: list[str]) -> bool:
    return all(row[1:])


def _has_amounts(row: list[str]) -> bool:
    return any(is_amount(value) and not YEAR.fullmatch(value) for value in row)


def _starts_with_dates(rows: Rows) -> bool:
    if len(rows) < ROWS_THAT_SHOW_DATES:
        return False
    return any(
        all(_DATE_OR_TIME.fullmatch(value) for value in values)
        for values in zip(*rows[:ROWS_THAT_SHOW_DATES], strict=True)
    )
