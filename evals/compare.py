"""Compare the rows of a predicted query with the rows of the reference query.

Two verdicts are reported for every case:

* ``exact``: BIRD's execution-accuracy rule. The two results, taken as sets of
  rows, must be equal. Row order is ignored; column order matters.
* ``lenient``: also true when the prediction returns the reference columns in
  another order, or with extra columns next to them (asking for "the name" and
  getting id and name). It shows how much of the gap is presentation rather
  than a wrong answer. It also accepts numbers rounded to two decimals.

Numbers are compared after rounding, so 2.5 (float) equals Decimal('2.50').
"""

from collections.abc import Sequence
from datetime import date, datetime, time
from decimal import Decimal
from itertools import permutations
from typing import Any

Row = tuple[Any, ...]

DECIMALS = 4
# Lenient: an answer rounded for display (16.36 for 16.3551) still counts.
ROUNDED_DECIMALS = 2
MAX_COLUMNS_FOR_PROJECTION = 8


def normalize(value: Any, decimals: int = DECIMALS) -> Any:
    if isinstance(value, bool) or value is None:
        return value
    if isinstance(value, int | float | Decimal):
        number = round(float(value), decimals)
        return 0.0 if number == 0 else number
    if isinstance(value, datetime | date | time):
        return value.isoformat()
    if isinstance(value, memoryview | bytes):
        return bytes(value).hex()
    if isinstance(value, str):
        return value.rstrip()  # PostgreSQL pads names of weekdays and CHAR columns
    return value


def normalize_rows(
    rows: Sequence[Sequence[Any]], decimals: int = DECIMALS
) -> list[Row]:
    return [tuple(normalize(value, decimals) for value in row) for row in rows]


def exact_match(
    predicted: Sequence[Sequence[Any]], gold: Sequence[Sequence[Any]]
) -> bool:
    return set(normalize_rows(predicted)) == set(normalize_rows(gold))


def lenient_match(
    predicted: Sequence[Sequence[Any]], gold: Sequence[Sequence[Any]]
) -> bool:
    return _projection_match(predicted, gold, DECIMALS) or _projection_match(
        predicted, gold, ROUNDED_DECIMALS
    )


def _projection_match(
    predicted: Sequence[Sequence[Any]], gold: Sequence[Sequence[Any]], decimals: int
) -> bool:
    pred = normalize_rows(predicted, decimals)
    want = set(normalize_rows(gold, decimals))
    if set(pred) == want:
        return True
    if not pred or not want:
        return False
    width = len(next(iter(want)))
    pred_width = len(pred[0])
    if width > pred_width or pred_width > MAX_COLUMNS_FOR_PROJECTION:
        return False
    for columns in permutations(range(pred_width), width):
        if {tuple(row[i] for i in columns) for row in pred} == want:
            return True
    return False
