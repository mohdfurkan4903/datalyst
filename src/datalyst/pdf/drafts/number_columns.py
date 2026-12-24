from datalyst.pdf.drafts.amounts import (
    is_amount,
    normalized_amount,
    stands_for_no_amount,
    stands_for_zero,
)
from datalyst.pdf.drafts.open_table import Rows
from datalyst.pdf.quoting import quoted

AMOUNT_SHARE = 0.6
MOST_SHOWN = 3
LONGEST_SHOWN = 30


def normalize_number_column(rows: Rows, column: int, name: str) -> list[str]:
    """Changes a column of amounts in ``rows`` so that it is read as numbers. Returns a
    doubt for the values that can't be."""
    values = [
        row[column]
        for row in rows
        if row[column] and not stands_for_no_amount(row[column])
    ]
    unreadable = [value for value in values if not is_amount(value)]
    readable = len(values) - len(unreadable)
    if not values or readable < AMOUNT_SHARE * len(values):
        return []

    has_few_percentages = _has_few_percentages(values, readable)
    for row in rows:
        amount = normalized_amount(row[column])
        if stands_for_no_amount(row[column]):
            row[column] = "0" if stands_for_zero(row[column]) else ""
        elif amount and has_few_percentages and amount.endswith("%"):
            row[column] = amount.removesuffix("%")
            _mark_label_as_percentage(row, column)
        elif amount:
            row[column] = amount
    return [_unreadable_doubt(name, unreadable)] if unreadable else []


def _has_few_percentages(values: list[str], readable: int) -> bool:
    """One percentage among amounts is a row of shares. One amount among percentages has
    lost its sign."""
    percentages = sum((normalized_amount(v) or "").endswith("%") for v in values)
    return 0 < percentages < 0.5 * readable


def _mark_label_as_percentage(row: list[str], column: int) -> None:
    if column and row[0] and "%" not in row[0]:
        row[0] = f"{row[0]} (%)"


def _unreadable_doubt(name: str, unreadable: list[str]) -> str:
    shown = quoted(unreadable, MOST_SHOWN, LONGEST_SHOWN, if_more=" and others")
    return (
        f"{name}: {shown} can't be read as a number. Correct it, or the whole column is "
        "kept as text."
    )
