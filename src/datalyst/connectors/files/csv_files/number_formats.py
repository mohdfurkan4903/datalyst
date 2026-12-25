"""How people write amounts, as regular expressions."""

SYMBOLS = "$€£¥₹"
_SIGN = rf"[-+]?\s*[{SYMBOLS}]?\s*[-+]?\s*"
_END = rf"\s*[{SYMBOLS}]?"
# 1,200.50 and 1.234,50. Without a separator or a symbol a value is a plain number,
# which was already read as one.
ENGLISH = rf"{_SIGN}([0-9]{{1,3}}(,[0-9]{{3}})+|[0-9]+)(\.[0-9]+)?{_END}"
EUROPEAN = rf"{_SIGN}([0-9]{{1,3}}(\.[0-9]{{3}})+|[0-9]+)(,[0-9]+)?{_END}"
ENGLISH_PERCENT = r"[-+]?([0-9]{1,3}(,[0-9]{3})+|[0-9]+)(\.[0-9]+)?\s*%"
EUROPEAN_PERCENT = r"[-+]?([0-9]{1,3}(\.[0-9]{3})+|[0-9]+)(,[0-9]+)?\s*%"
# 1.234 or 1.234.567, but not 0.125: nobody groups digits after a zero.
GROUPED_BY_DOTS = r"[-+]?([1-9][0-9]{0,2}(\.[0-9]{3})+|[0-9]{1,3})"


def grouped_by_dots_sql(text: str) -> str:
    """Whether every value of a column can be thousands, and one has a dot."""
    return (
        f"bool_and(regexp_full_match({text}, '{GROUPED_BY_DOTS}')) "
        f"AND bool_or(contains({text}, '.'))"
    )
