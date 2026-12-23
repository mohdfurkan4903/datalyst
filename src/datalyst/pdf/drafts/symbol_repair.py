"""On a scan a $ is read as an S, and a % as an 8 or not at all."""

import re

from datalyst.pdf.currency import ANY_SIGN
from datalyst.pdf.drafts.amounts import is_amount
from datalyst.pdf.drafts.open_table import Rows
from datalyst.pdf.quoting import quoted

SYMBOL_SHARE = 0.3
MOST_SHOWN = 8
_S_FOR_DOLLAR = re.compile(r"\(?-?S\d[\d,]*(\.\d+)?\)?")


def repair_symbols(rows: Rows, column: int, name: str) -> list[str]:
    """Puts the $ right, and returns doubts for signs that only the page can show."""
    for row in rows:
        if _S_FOR_DOLLAR.fullmatch(row[column]):
            row[column] = row[column].replace("S", "$")
    values = [row[column] for row in rows if row[column]]
    return [
        *_lost_sign(name, values, "%", re.compile(r"%$")),
        *_lost_sign(name, values, "currency", re.compile(ANY_SIGN)),
    ]


def _lost_sign(
    name: str, values: list[str], sign_name: str, sign_pattern: re.Pattern[str]
) -> list[str]:
    without_sign = [value for value in values if not sign_pattern.search(value)]
    with_sign = len(values) - len(without_sign)
    suspects = [value for value in without_sign if is_amount(value)]
    if not suspects or with_sign < SYMBOL_SHARE * len(values):
        return []
    doubt = (
        f"{name}: {quoted(suspects, MOST_SHOWN)} may have lost a {sign_name} sign, or "
        "have it read as a digit. Correct them."
    )
    return [doubt]
