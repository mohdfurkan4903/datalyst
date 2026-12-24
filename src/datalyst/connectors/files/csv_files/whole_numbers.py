"""Keeps every digit of whole numbers past 64 bits. DuckDB would round them, and two
ids become one."""

from itertools import batched

import duckdb

from datalyst.connectors.files.csv_files.reading import (
    ALL_AS_TEXT,
    DECIMAL_COMMA,
    CsvReading,
    read_with,
)
from datalyst.connectors.files.csv_files.table_column import TableColumn
from datalyst.connectors.files.sql_text import literal, quote

_PAST_64_BITS = 2**63
_MOST_DECIMAL_DIGITS = 38


def with_exact_whole_numbers(
    db: duckdb.DuckDBPyConnection, reading: CsvReading
) -> CsvReading:
    rounded = _rounded_columns(db, reading)
    types = _exact_types(db, reading, rounded) if rounded else {}
    if not types:
        return reading
    listed = ", ".join(
        f"'{literal(column)}': '{data_type}'" for column, data_type in types.items()
    )
    return read_with(db, reading.text, f"{reading.options}, types = {{{listed}}}")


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


def _rounded_columns(db: duckdb.DuckDBPyConnection, reading: CsvReading) -> list[str]:
    """Columns read as DOUBLE, with numbers so large that digits may be lost."""
    doubles = [c.name for c in reading.columns if c.data_type == "DOUBLE"]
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
    as_text = f"{reading.options.replace(DECIMAL_COMMA, '')}{ALL_AS_TEXT}"
    answer = db.execute(
        f"SELECT {checks} FROM read_csv({reading.text.arguments}{as_text})"
    ).fetchone()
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
