"""Amounts written for people ("$1,200.50", "12%", "1.234,50") read as numbers."""

from collections.abc import Sequence

from datalyst.connectors.files.profiling import quote

_SYMBOLS = "$€£¥₹"
_SIGN = rf"[-+]?\s*[{_SYMBOLS}]?\s*[-+]?\s*"
_END = rf"\s*[{_SYMBOLS}]?"
# 1,200.50 and 1.234,50. Without a separator or a symbol a value is a plain number,
# which was already read as one.
_ENGLISH = rf"{_SIGN}([0-9]{{1,3}}(,[0-9]{{3}})+|[0-9]+)(\.[0-9]+)?{_END}"
_EUROPEAN = rf"{_SIGN}([0-9]{{1,3}}(\.[0-9]{{3}})+|[0-9]+)(,[0-9]+)?{_END}"
_PERCENT = r"[-+]?[0-9]+([.,][0-9]+)?\s*%"
_PERCENT_NAMES = ("percent", "pct", "prozent")


def read_amounts(
    db, relation: str, found: Sequence[tuple[str, str]], names: list[str]
) -> tuple[list[str], list[str], list[str], dict[str, str]]:
    """The SQL for each column's values, the columns' names, notes, and the currency
    of the columns that had one. Only a column
    where every value is such an amount is changed; one that isn't stays as text."""
    values = [quote(old) for old, _ in found]
    names, notes = list(names), []
    currencies: dict[str, str] = {}
    texts = [i for i, (_, kind) in enumerate(found) if kind == "VARCHAR"]
    if not texts:
        return values, names, notes, currencies
    checks = ", ".join(_checks(values[i]) for i in texts)
    answer = db.execute(f"SELECT {checks} FROM {relation}").fetchone()
    for at, i in enumerate(texts):
        english, european, decimal_comma, percent, written, symbols = answer[
            at * 6 : at * 6 + 6
        ]
        if percent:
            values[i] = _number(values[i], comma_is_decimal=True, keep_dot=True)
            if not any(word in names[i] for word in _PERCENT_NAMES):
                names[i] = _free(f"{names[i][:55]}_percent", names)
            notes.append(f"{names[i]} holds percentages as numbers: 12% is 12.")
            continue
        found_symbols = symbols or []
        if len(found_symbols) > 1 or not written:
            continue  # amounts in several currencies can't be added up
        if english and not (found_symbols and _only_dots(db, relation, values[i])):
            values[i] = _number(values[i], comma_is_decimal=False)
        elif european and decimal_comma:
            values[i] = _number(values[i], comma_is_decimal=True)
        else:
            continue
        if found_symbols:
            currencies[names[i]] = found_symbols[0]
            notes.append(
                f"{names[i]} was read as numbers; it is in {found_symbols[0]}."
            )
    return values, names, notes, currencies


def _checks(column: str) -> str:
    text = f"nullif(trim({column}), '')"
    symbol = f"nullif(regexp_extract({text}, '[{_SYMBOLS}]'), '')"
    return ", ".join(
        (
            f"bool_and(regexp_full_match({text}, '{_ENGLISH}'))",
            f"bool_and(regexp_full_match({text}, '{_EUROPEAN}'))",
            f"bool_or(regexp_matches({text}, ',[0-9]+[^0-9]*$'))",
            f"bool_and(regexp_full_match({text}, '{_PERCENT}'))",
            f"bool_or(regexp_matches({text}, '[{_SYMBOLS},]'))",
            f"list(DISTINCT {symbol}) FILTER ({symbol} IS NOT NULL)",
        )
    )


def _only_dots(db, relation: str, column: str) -> bool:
    """€1.234 is a thousand or one and a bit: nothing in the file says which."""
    return db.execute(
        f"SELECT bool_and(regexp_matches(trim({column}), "
        f"'^[^0-9]*[0-9]{{1,3}}(\\.[0-9]{{3}})+[^0-9]*$')) FROM {relation} "
        f"WHERE trim({column}) <> ''"
    ).fetchone()[0]


def _number(column: str, *, comma_is_decimal: bool, keep_dot: bool = False) -> str:
    kept = "0-9,.+-" if comma_is_decimal else "0-9.+-"
    text = f"regexp_replace({column}, '[^{kept}]', '', 'g')"
    if comma_is_decimal:
        if not keep_dot:
            text = f"replace({text}, '.', '')"
        text = f"replace({text}, ',', '.')"
    return f"CAST(nullif({text}, '') AS DOUBLE)"


def _free(name: str, names: list[str]) -> str:
    unique, count = name, 1
    while unique in names:
        count += 1
        unique = f"{name}_{count}"
    return unique
