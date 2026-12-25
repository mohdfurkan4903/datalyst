"""Keeps the values of rows that have more of them than there are columns. DuckDB finds
out how many columns a file has from some of its rows, and drops what goes beyond."""

from dataclasses import replace

import duckdb

from datalyst.connectors.files.csv_files.reading import (
    DECIMAL_COMMA,
    DOUBLE_QUOTES,
    LEAVE_OUT_UNREADABLE_ROWS,
    UNEVEN_ROWS,
    CsvReading,
)
from datalyst.connectors.files.names import free_name
from datalyst.connectors.files.source_columns import SourceColumn
from datalyst.connectors.files.sql_text import literal, quote

_COLUMNS_ADDED = 8
_MOST_COLUMNS = 1000
_NONE = "(empty)"  # DuckDB's word for no quotes, no escapes or no comments


def with_extra_values(db: duckdb.DuckDBPyConnection, reading: CsvReading) -> CsvReading:
    """Adds as many columns as the longest row needs."""
    if UNEVEN_ROWS not in reading.options:
        return reading
    guessed = _guessed_layout(db, reading)
    columns = reading.columns
    while len(columns) < _MOST_COLUMNS:
        added = _more_columns(columns)
        needed = _count_needed(
            db, _with_columns(reading, guessed, columns + added), added
        )
        columns = columns + added[:needed]
        if needed < len(added):
            break
    return _with_columns(reading, guessed, columns)


def _guessed_layout(db: duckdb.DuckDBPyConnection, reading: CsvReading) -> str:
    """Said outright, as DuckDB guesses differently when it is given more columns."""
    delimiter, quote_mark, escape, comment, *rest = db.execute(
        "SELECT Delimiter, Quote, Escape, Comment, SkipRows, HasHeader, "
        f"DateFormat, TimestampFormat FROM {reading.guess}"
    ).fetchone()
    skipped_rows, has_header, date_format, timestamp_format = rest
    layout = (
        f", auto_detect = false, skip = {skipped_rows}, header = {has_header}"
        f", delim = '{literal(delimiter)}'{_quote_options(quote_mark, escape)}"
    )
    if comment != _NONE:
        layout += f", comment = '{literal(comment)}'"
    if date_format:
        layout += f", dateformat = '{literal(date_format)}'"
    if timestamp_format:
        layout += f", timestampformat = '{literal(timestamp_format)}'"
    kept = (UNEVEN_ROWS, DECIMAL_COMMA, LEAVE_OUT_UNREADABLE_ROWS)
    return layout + "".join(option for option in kept if option in reading.options)


def _quote_options(quote_mark: str, escape: str) -> str:
    if quote_mark == _NONE:
        # Among rows of different lengths, quotes can be taken for a part of values.
        return DOUBLE_QUOTES
    escape = "" if escape == _NONE else escape
    return f", quote = '{literal(quote_mark)}', escape = '{literal(escape)}'"


def _more_columns(columns: list[SourceColumn]) -> list[SourceColumn]:
    names = [column.name for column in columns]
    for position in range(len(columns), len(columns) + _COLUMNS_ADDED):
        names.append(free_name(f"column{position}", names))
    return [SourceColumn(name, "VARCHAR") for name in names[len(columns) :]]


def _with_columns(
    reading: CsvReading, guessed: str, columns: list[SourceColumn]
) -> CsvReading:
    as_text = [SourceColumn(column.name, "VARCHAR") for column in columns]
    return replace(
        reading,
        columns=columns,
        layout=f"{guessed}{_list_columns(columns)}",
        text_layout=f"{guessed}{_list_columns(as_text)}",
    )


def _list_columns(columns: list[SourceColumn]) -> str:
    listed = ", ".join(f"'{literal(c.name)}': '{c.data_type}'" for c in columns)
    return f", columns = {{{listed}}}"


def _count_needed(
    db: duckdb.DuckDBPyConnection, reading: CsvReading, added: list[SourceColumn]
) -> int:
    """How many of the added columns: up to the last one with a value."""
    counts = ", ".join(f"count({quote(column.name)})" for column in added)
    values = db.execute(f"SELECT {counts} FROM {reading.relation}").fetchone()
    return max((n for n, count in enumerate(values, start=1) if count), default=0)
