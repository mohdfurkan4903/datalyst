"""Keeps codes and long ids the way they are written. DuckDB would read the code 1E5
as 100000, and round whole numbers past 64 bits, so that two ids become one."""

from itertools import batched

import duckdb

from datalyst.connectors.files.csv_files.reading import (
    CsvReading,
    with_types,
)
from datalyst.connectors.files.csv_files.table_column import TableColumn
from datalyst.connectors.files.sql_text import quote

_PAST_64_BITS = 2**63
_MOST_DECIMAL_DIGITS = 38


def with_exact_whole_numbers(
    db: duckdb.DuckDBPyConnection, reading: CsvReading
) -> CsvReading:
    types = dict.fromkeys(_code_columns(db, reading), "VARCHAR")
    rounded = [name for name in _rounded_columns(db, reading) if name not in types]
    if rounded:
        types |= _exact_types(db, reading, rounded)
    return with_types(db, reading, types) if types else reading


def exact_value(
    db: duckdb.DuckDBPyConnection, relation: str, column: TableColumn
) -> str:
    """Parquet has no whole numbers of 128 bits: they'd be saved rounded."""
    if column.data_type not in ("HUGEINT", "UHUGEINT"):
        return column.value
    most_digits = db.execute(
        f"SELECT max(length(trim(CAST({column.value} AS VARCHAR), '-'))) "
        f"FROM {relation}"
    ).fetchone()[0]
    return f"CAST({column.value} AS {_exact_type(most_digits)})"


def _code_columns(db: duckdb.DuckDBPyConnection, reading: CsvReading) -> list[str]:
    """Columns with codes such as 1E5 between whole numbers. Programs write the number
    as 1E+05 or 1.0E5."""
    doubles = _doubles(reading)
    if not doubles:
        return []
    checks = ", ".join(
        f"bool_and(regexp_full_match(trim({quote(name)}), '[0-9]+([eE][0-9]+)?')) "
        f"AND bool_or(regexp_matches({quote(name)}, '[eE]'))"
        for name in doubles
    )
    answer = db.execute(f"SELECT {checks} FROM {reading.as_text}").fetchone()
    return [name for name, is_code in zip(doubles, answer, strict=True) if is_code]


def _doubles(reading: CsvReading) -> list[str]:
    return [c.name for c in reading.columns if c.data_type == "DOUBLE"]


def _rounded_columns(db: duckdb.DuckDBPyConnection, reading: CsvReading) -> list[str]:
    """Columns read as DOUBLE, with numbers so large that digits may be lost."""
    doubles = _doubles(reading)
    if not doubles:
        return []
    maximums = ", ".join(f"max(abs({quote(name)}))" for name in doubles)
    largest = db.execute(f"SELECT {maximums} FROM {reading.relation}").fetchone()
    return [
        name
        for name, value in zip(doubles, largest, strict=True)
        if value and value >= _PAST_64_BITS
    ]


def _exact_types(
    db: duckdb.DuckDBPyConnection, reading: CsvReading, columns: list[str]
) -> dict[str, str]:
    """The type for each of the columns that has only whole numbers."""
    checks = ", ".join(
        f"bool_and(regexp_full_match(trim({quote(name)}), '[+-]?[0-9]+')), "
        f"max(length(trim({quote(name)})))"
        for name in columns
    )
    answer = db.execute(f"SELECT {checks} FROM {reading.as_text}").fetchone()
    return {
        name: _exact_type(most_digits)
        for name, (is_whole, most_digits) in zip(
            columns, batched(answer, 2), strict=True
        )
        if is_whole
    }


def _exact_type(most_digits: int) -> str:
    if most_digits <= _MOST_DECIMAL_DIGITS:
        return f"DECIMAL({_MOST_DECIMAL_DIGITS}, 0)"
    return "VARCHAR"
