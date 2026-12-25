"""Finds out how a CSV file is laid out. DuckDB guesses well, but some of its guesses
lose rows, digits or numbers: those are noticed and corrected here."""

import csv
import re
from itertools import islice

import duckdb

from datalyst.connectors.files.csv_files.date_order import with_one_date_order
from datalyst.connectors.files.csv_files.decimal_commas import (
    with_decimal_commas,
    with_dots_in_thousands,
)
from datalyst.connectors.files.csv_files.extra_values import with_extra_values
from datalyst.connectors.files.csv_files.reading import (
    GUESS_FROM_ALL_ROWS,
    GUESS_FROM_FIRST_ROWS,
    LONGEST_ROW,
    UNEVEN_ROWS,
    WRITTEN_HERE,
    CsvReading,
    CsvText,
    read_with,
)
from datalyst.connectors.files.csv_files.whole_numbers import with_exact_whole_numbers
from datalyst.connectors.files.writing import NOTHING_TOLD, ToldWriting

_SEPARATOR = re.compile(r"[,;|\t]")


def find_layout(
    db: duckdb.DuckDBPyConnection,
    text: CsvText,
    options: str,
    told: ToldWriting = NOTHING_TOLD,
) -> CsvReading:
    reading = _first_reading(db, text, options)
    if not options.startswith(WRITTEN_HERE):
        reading = _with_uneven_rows(db, reading)
        reading = with_decimal_commas(db, reading)
    reading = with_exact_whole_numbers(db, reading)
    reading = with_dots_in_thousands(db, reading, told["numbers"])
    reading = with_one_date_order(db, reading, told["dates"])
    return with_extra_values(db, reading)


def _first_reading(
    db: duckdb.DuckDBPyConnection, text: CsvText, options: str
) -> CsvReading:
    """The first rows are enough to guess from, unless a later one shows more: 19.49
    below 20,000 whole prices would be read as 19."""
    reading = read_with(db, text, options)
    if options != GUESS_FROM_FIRST_ROWS:
        return reading
    # Not used every time, as DuckDB would guess again whenever the file is read.
    from_all_rows = read_with(db, text, GUESS_FROM_ALL_ROWS)
    return reading if from_all_rows.columns == reading.columns else from_all_rows


def _with_uneven_rows(db: duckdb.DuckDBPyConnection, reading: CsvReading) -> CsvReading:
    if reading.options not in (GUESS_FROM_FIRST_ROWS, GUESS_FROM_ALL_ROWS):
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
