"""Amounts written for people ("$1,200.50", "12%", "1.234,50") read as numbers."""

from itertools import batched
from typing import NamedTuple

import duckdb

from datalyst.connectors.files.csv_files.number_formats import (
    ENGLISH,
    ENGLISH_PERCENT,
    EUROPEAN,
    EUROPEAN_PERCENT,
    SYMBOLS,
    grouped_by_dots_sql,
)
from datalyst.connectors.files.csv_files.reading import CsvReading
from datalyst.connectors.files.csv_files.table_column import TableColumn
from datalyst.connectors.files.names import free_name

_PERCENT_NAMES = ("percent", "pct", "prozent")
_LONGEST_NAME_BEFORE_PERCENT = 55


class _Findings(NamedTuple):
    """What the values of a text column look like, in the order of ``_checks_sql``."""

    all_english: bool | None  # None: the column is empty
    all_european: bool | None
    any_decimal_comma: bool | None
    all_english_percent: bool | None
    all_european_percent: bool | None
    any_symbol_or_comma: bool | None
    symbols: list[str] | None
    all_grouped_by_dots: bool | None


def read_amounts(
    db: duckdb.DuckDBPyConnection, reading: CsvReading, columns: list[TableColumn]
) -> list[str]:
    """Changes the ``columns`` where every value is such an amount, and returns notes
    about them. A column with anything else in it stays as text."""
    text_columns = [column for column in columns if column.data_type == "VARCHAR"]
    if not text_columns:
        return []
    notes = []
    relation, commas = reading.relation, reading.has_decimal_commas
    findings = _look_at_values(db, relation, text_columns)
    for column, found in zip(text_columns, findings, strict=True):
        if percent := _percent_sql(column.value, found, commas):
            column.value = percent
            column.name = _percent_name(column.name, [c.name for c in columns])
            notes.append(f"{column.name} holds percentages as numbers: 12% is 12.")
        elif commas and found.all_grouped_by_dots:
            column.value = _european_sql(column.value)
            notes.append(
                f"{column.name}: 1.234 was read as 1234, because other numbers in the "
                "file have a decimal comma."
            )
        elif number := _number_sql(db, relation, column.value, found, commas):
            column.value = number
            if found.symbols:
                column.currency = found.symbols[0]
                notes.append(
                    f"{column.name} was read as numbers; it is in {column.currency}."
                )
    return notes


def _look_at_values(
    db: duckdb.DuckDBPyConnection, relation: str, columns: list[TableColumn]
) -> list[_Findings]:
    checks = ", ".join(_checks_sql(column.value) for column in columns)
    answer = db.execute(f"SELECT {checks} FROM {relation}").fetchone()
    return [_Findings(*found) for found in batched(answer, len(_Findings._fields))]


def _checks_sql(value: str) -> str:
    text = f"nullif(trim({value}), '')"
    symbol = f"nullif(regexp_extract({text}, '[{SYMBOLS}]'), '')"
    return ", ".join(
        (
            f"bool_and(regexp_full_match({text}, '{ENGLISH}'))",
            f"bool_and(regexp_full_match({text}, '{EUROPEAN}'))",
            f"bool_or(regexp_matches({text}, ',[0-9]+[^0-9]*$'))",
            f"bool_and(regexp_full_match({text}, '{ENGLISH_PERCENT}'))",
            f"bool_and(regexp_full_match({text}, '{EUROPEAN_PERCENT}'))",
            f"bool_or(regexp_matches({text}, '[{SYMBOLS},]'))",
            f"list(DISTINCT {symbol}) FILTER ({symbol} IS NOT NULL)",
            grouped_by_dots_sql(text),
        )
    )


def _number_sql(
    db: duckdb.DuckDBPyConnection,
    relation: str,
    value: str,
    found: _Findings,
    has_decimal_commas: bool,
) -> str | None:
    """None if the column should stay as text."""
    if not found.any_symbol_or_comma:
        return None
    if found.symbols and len(found.symbols) > 1:
        return None  # amounts in several currencies can't be added up
    if found.all_european and has_decimal_commas:
        return _european_sql(value)
    if found.all_english and not (
        found.symbols and _has_only_dots(db, relation, value)
    ):
        return _english_sql(value)
    if found.all_european and found.any_decimal_comma:
        return _european_sql(value)
    return None


def _percent_sql(value: str, found: _Findings, has_decimal_commas: bool) -> str | None:
    """None if the column holds anything but percentages."""
    if found.all_european_percent and has_decimal_commas:
        return _european_sql(value)
    if found.all_english_percent:
        return _english_sql(value)
    if found.all_european_percent:
        return _european_sql(value)
    return None


def _has_only_dots(db: duckdb.DuckDBPyConnection, relation: str, value: str) -> bool:
    """€1.234 is a thousand or one and a bit: nothing in the file says which."""
    return db.execute(
        f"SELECT bool_and(regexp_matches(trim({value}), "
        f"'^[^0-9]*[0-9]{{1,3}}(\\.[0-9]{{3}})+[^0-9]*$')) FROM {relation} "
        f"WHERE trim({value}) <> ''"
    ).fetchone()[0]


def _english_sql(value: str) -> str:
    return _as_double(_only(value, "0-9.+-"))


def _european_sql(value: str) -> str:
    without_dots = f"replace({_only(value, '0-9,.+-')}, '.', '')"
    return _as_double(f"replace({without_dots}, ',', '.')")


def _only(value: str, characters: str) -> str:
    return f"regexp_replace({value}, '[^{characters}]', '', 'g')"


def _as_double(text: str) -> str:
    return f"CAST(nullif({text}, '') AS DOUBLE)"


def _percent_name(name: str, taken: list[str]) -> str:
    if any(word in name for word in _PERCENT_NAMES):
        return name
    return free_name(f"{name[:_LONGEST_NAME_BEFORE_PERCENT]}_percent", taken)
