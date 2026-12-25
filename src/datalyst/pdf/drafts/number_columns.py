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
    amounts = [value for value in values if is_amount(value)]
    unreadable = [value for value in values if not is_amount(value)]
    if not values or len(amounts) < AMOUNT_SHARE * len(values):
        return []

    has_few_percentages = _has_few_percentages(amounts)
    for row in rows:
        row[column] = _normalized_value(row[column])
        if has_few_percentages and _is_percentage(row[column]):
            row[column] = row[column].removesuffix("%")
            _mark_label_as_percentage(row, column)
    return [_unreadable_doubt(name, unreadable)] if unreadable else []


def _normalized_value(value: str) -> str:
    if stands_for_no_amount(value):
        return "0" if stands_for_zero(value) else ""
    return normalized_amount(value) or value


def _has_few_percentages(amounts: list[str]) -> bool:
    """One percentage among amounts is a row of shares. One amount among percentages has
    lost its sign."""
    percentages = sum(_is_percentage(amount) for amount in amounts)
    return 0 < percentages < 0.5 * len(amounts)


def _is_percentage(value: str) -> bool:
    return (normalized_amount(value) or "").endswith("%")


def _mark_label_as_percentage(row: list[str], column: int) -> None:
    if column and row[0] and "%" not in row[0]:
        row[0] = f"{row[0]} (%)"


def _unreadable_doubt(name: str, unreadable: list[str]) -> str:
    shown = quoted(unreadable, MOST_SHOWN, LONGEST_SHOWN, if_more=" and others")
    return (
        f"{name}: {shown} can't be read as a number. Correct it, or the whole column is "
        "kept as text."
    )
