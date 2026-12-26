import re

import pandas as pd

from ui.result_data import drawable, laid_out, unique_names

# Not "-5" or "+47 123 456": a sign before a number is no formula.
_FORMULA = re.compile(r"[=@\t\r]|[+-](?![\d\s().,-]*$|Infinity$)")


def result_frame(result: dict) -> pd.DataFrame:
    rows = drawable(result["rows"])
    # Without a type yet: pandas would make floats of whole numbers with a gap.
    frame = pd.DataFrame(rows, columns=unique_names(result["columns"]), dtype=object)
    return frame.apply(_typed)


def _typed(column: pd.Series) -> pd.Series:
    """Whole numbers with a gap stay whole: a float shows 1 as 1.0, and changes the
    last digits of a long id."""
    known = column.dropna()
    has_gap = len(known) < len(column)
    if has_gap and len(known) and all(type(value) is int for value in known):
        return column.astype("Int64")
    return column.infer_objects()


def csv_file(result: dict) -> bytes:
    """The rows as CSV. Excel runs a cell that starts like a formula, and the text
    can come from anyone who filled in a form: a quote in front keeps it text."""

    def safe(value):
        if isinstance(value, str) and _FORMULA.match(value):
            return f"'{value}"
        return value

    frame = result_frame(laid_out(result))
    frame = frame.astype(object).map(safe).rename(columns=safe)
    return frame.to_csv(index=False).encode()
