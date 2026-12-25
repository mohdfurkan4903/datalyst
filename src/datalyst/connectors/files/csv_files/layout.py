"""Finds out how a CSV file is laid out. DuckDB guesses well, but some of its guesses
lose rows, digits or numbers: those are noticed and corrected here."""

import csv
import re
from itertools import islice

import duckdb

from datalyst.connectors.files.csv_files.extra_values import with_extra_values
from datalyst.connectors.files.csv_files.reading import (
    ALL_AS_TEXT,
    DECIMAL_COMMA,
    GUESS_FROM_ALL_ROWS,
    LONGEST_ROW,
    SEMICOLONS,
    UNEVEN_ROWS,
    WRITTEN_HERE,
    CsvReading,
    CsvText,
    read_with,
)
from datalyst.connectors.files.csv_files.whole_numbers import with_exact_whole_numbers

_SEPARATOR = re.compile(r"[,;|\t]")


def find_layout(
    db: duckdb.DuckDBPyConnection, text: CsvText, options: str
) -> CsvReading:
    reading = read_with(db, text, options)
    if not options.startswith(WRITTEN_HERE):
        reading = _with_uneven_rows(db, reading)
        reading = _with_decimal_commas(db, reading)
    return with_extra_values(db, with_exact_whole_numbers(db, reading))


def _with_uneven_rows(db: duckdb.DuckDBPyConnection, reading: CsvReading) -> CsvReading:
    if reading.options not in ("", GUESS_FROM_ALL_ROWS):
        return reading
    options = f"{reading.options}{UNEVEN_ROWS}"
    if _takes_lines_as_values(reading):
        uneven = read_with(db, reading.text, options)
        return uneven if len(uneven.columns) > 1 else reading
    if _skips_data(db, reading):
        return read_with(db, reading.text, options)
    return reading


def _takes_lines_as_values(reading: CsvReading) -> bool:
    """What DuckDB does with rows of different lengths."""
    names = [column.name for column in reading.columns]
    return len(names) == 1 and bool(_SEPARATOR.search(names[0]))


def _skips_data(db: duckdb.DuckDBPyConnection, reading: CsvReading) -> bool:
    """Whether reading would start below rows of data, rather than below a title.
    With one longer row, DuckDB starts at it and leaves out all rows before."""
    delimiter, skipped_rows, has_header, column_count = db.execute(
        f"SELECT Delimiter, SkipRows, HasHeader, len(Columns) FROM {reading.guess}"
    ).fetchone()
    if not skipped_rows or len(delimiter) != 1:
        return False
    filled = _values_in_first_line(reading.text, delimiter, skipped_rows)
    is_title = filled < 2 or (has_header and filled * 2 < column_count)
    return not is_title


def _values_in_first_line(text: CsvText, delimiter: str, most_rows: int) -> int:
    """Of the first line with anything in it: names, or a title."""
    csv.field_size_limit(LONGEST_ROW)
    with text.path.open(encoding="utf-8", newline="") as file:
        for row in islice(csv.reader(file, delimiter=delimiter), most_rows):
            if filled := sum(1 for value in row if value.strip()):
                return filled
    return 0


def _with_decimal_commas(
    db: duckdb.DuckDBPyConnection, reading: CsvReading
) -> CsvReading:
    """Where values are separated by ";", 1,5 is one and a half."""
    if ALL_AS_TEXT in reading.options or not _count_text_columns(reading):
        return reading
    options = f"{reading.options}{SEMICOLONS}{DECIMAL_COMMA}"
    european = read_with(db, reading.text, options)
    has_same_columns = _names(european) == _names(reading)
    has_more_numbers = _count_text_columns(european) < _count_text_columns(reading)
    return european if has_same_columns and has_more_numbers else reading


def _names(reading: CsvReading) -> list[str]:
    return [column.name for column in reading.columns]


def _count_text_columns(reading: CsvReading) -> int:
    return sum(1 for column in reading.columns if column.data_type == "VARCHAR")
