"""Finds out whether a file is written like 1.234,50. DuckDB reads each column by
itself: it takes 1.234 for a bit more than one, though the prices next to it are
written as 12,50."""

from dataclasses import replace

import duckdb

from datalyst.connectors.files.csv_files.number_formats import (
    ENGLISH,
    ENGLISH_PERCENT,
    EUROPEAN,
    EUROPEAN_PERCENT,
    GROUPED_BY_DOTS,
    grouped_by_dots_sql,
)
from datalyst.connectors.files.csv_files.reading import (
    ALL_AS_TEXT,
    DECIMAL_COMMA,
    SEMICOLONS,
    CsvReading,
    read_with,
    with_types,
)
from datalyst.connectors.files.sql_text import quote
from datalyst.connectors.files.writing import DecimalMark


def with_decimal_commas(
    db: duckdb.DuckDBPyConnection, reading: CsvReading
) -> CsvReading:
    """Where values are separated by ";", 1,5 is one and a half."""
    if ALL_AS_TEXT in reading.options or not _names(reading, "VARCHAR"):
        return reading
    options = f"{reading.options}{SEMICOLONS}{DECIMAL_COMMA}"
    european = read_with(db, reading.text, options)
    has_same_columns = _names(european) == _names(reading)
    has_more_numbers = len(_names(european, "VARCHAR")) < len(
        _names(reading, "VARCHAR")
    )
    return european if has_same_columns and has_more_numbers else reading


def with_dots_in_thousands(
    db: duckdb.DuckDBPyConnection, reading: CsvReading, told: DecimalMark | None
) -> CsvReading:
    """If one column has decimal commas, and none has decimal dots, then 1.234 is
    1234. So it is if the file proves neither, and commas were ``told``. Such
    columns are left as text here, and read by ``read_amounts``."""
    has_commas = told == "comma" or has_decimal_commas(db, reading)
    if not has_commas or has_decimal_dots(db, reading):
        return reading
    if grouped := grouped_by_dots(db, reading):
        reading = with_types(db, reading, dict.fromkeys(grouped, "VARCHAR"))
    return replace(reading, has_decimal_commas=True)


def grouped_by_dots(db: duckdb.DuckDBPyConnection, reading: CsvReading) -> list[str]:
    """The columns read as decimals that can hold thousands: 1.234, but not 1.5."""
    doubles = _names(reading, "DOUBLE")
    checks = [grouped_by_dots_sql(text) for text in map(_trimmed, doubles)]
    found = _ask(db, reading, checks)
    return [name for name, is_grouped in zip(doubles, found, strict=True) if is_grouped]


def may_have_other_marks(db: duckdb.DuckDBPyConnection, reading: CsvReading) -> bool:
    """Whether a column would hold other numbers if a comma were the decimal mark."""
    checks = [
        f"bool_and(regexp_full_match({text}, '{EUROPEAN}|{EUROPEAN_PERCENT}')) "
        f"AND bool_or(regexp_matches({text}, '[.,]'))"
        for text in map(_trimmed, _names(reading, "DOUBLE", "VARCHAR"))
    ]
    return any(_ask(db, reading, checks))


def has_decimal_commas(db: duckdb.DuckDBPyConnection, reading: CsvReading) -> bool:
    if DECIMAL_COMMA in reading.options:
        return True
    checks = [
        f"bool_and(regexp_full_match({text}, '{EUROPEAN}|{EUROPEAN_PERCENT}')) "
        f"AND NOT bool_and(regexp_full_match({text}, '{ENGLISH}|{ENGLISH_PERCENT}')) "
        f"AND bool_or(contains({text}, ','))"
        for text in map(_trimmed, _names(reading, "VARCHAR"))
    ]
    return any(_ask(db, reading, checks))


def has_decimal_dots(db: duckdb.DuckDBPyConnection, reading: CsvReading) -> bool:
    """Whether a number has a dot that can't be for thousands, as in 1.5."""
    checks = [
        f"bool_or(contains({text}, '.') "
        f"AND NOT regexp_full_match({text}, '{GROUPED_BY_DOTS}'))"
        for text in map(_trimmed, _names(reading, "DOUBLE"))
    ] + [
        f"bool_and(regexp_full_match({text}, '{ENGLISH}|{ENGLISH_PERCENT}')) "
        f"AND bool_or(contains({text}, '.') "
        f"AND NOT regexp_full_match({text}, '{EUROPEAN}|{EUROPEAN_PERCENT}'))"
        for text in map(_trimmed, _names(reading, "VARCHAR"))
    ]
    return any(_ask(db, reading, checks))


def _names(reading: CsvReading, *data_types: str) -> list[str]:
    """All names, or those of the columns of these types."""
    return [
        c.name for c in reading.columns if not data_types or c.data_type in data_types
    ]


def _trimmed(name: str) -> str:
    return f"nullif(trim({quote(name)}), '')"


def _ask(
    db: duckdb.DuckDBPyConnection, reading: CsvReading, checks: list[str]
) -> tuple:
    if not checks:
        return ()
    return db.execute(f"SELECT {', '.join(checks)} FROM {reading.as_text}").fetchone()
