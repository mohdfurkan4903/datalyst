"""What a person should know about how their CSV file was read."""

import duckdb

from datalyst.connectors.files.csv_files.date_order import date_order, days_after_12
from datalyst.connectors.files.csv_files.decimal_commas import (
    grouped_by_dots,
    has_decimal_dots,
)
from datalyst.connectors.files.csv_files.reading import CsvReading
from datalyst.connectors.files.csv_files.table_column import TableColumn
from datalyst.connectors.files.sql_text import quote
from datalyst.connectors.files.writing import EXAMPLES

MOST_COLUMNS_NAMED = 3


def note_extra_values(
    db: duckdb.DuckDBPyConnection, reading: CsvReading, columns: list[TableColumn]
) -> list[str]:
    """Rows with more values than the first line has names, usually from a comma
    that needed quotes."""
    # What DuckDB calls the columns that have no name.
    unnamed = [
        column
        for position, column in enumerate(columns)
        if column.source_name == f"column{position}"
    ]
    if not unnamed or len(unnamed) == len(columns):
        return []
    is_filled = " OR ".join(f"{quote(c.source_name)} IS NOT NULL" for c in unnamed)
    first_row, row_count = db.execute(
        f"SELECT min(n), count(*) FROM (SELECT *, row_number() OVER () AS n "
        f"FROM {reading.relation}) WHERE {is_filled}"
    ).fetchone()
    if not row_count:
        return []
    rows_have = "1 row has" if row_count == 1 else f"{row_count:,} rows have"
    where = ", ".join(column.name for column in unnamed[:MOST_COLUMNS_NAMED])
    note = (
        f"{rows_have} more values than there are column names, first in row "
        f"{first_row}. The extra ones are in {where}. If a value has a comma in "
        'it, put it in quotes ("Smith, John") and upload the file again.'
    )
    return [note]


def note_lost_rows(db: duckdb.DuckDBPyConnection, reading: CsvReading) -> list[str]:
    if "store_rejects" not in reading.options:
        return []
    # DuckDB only knows them once it has read the whole file.
    db.execute(f"SELECT count(*) FROM {reading.relation}").fetchone()
    lost = db.execute("SELECT count(DISTINCT line) FROM reject_errors").fetchone()[0]
    return [f"{lost:,} rows could not be read and were left out."] if lost else []


def note_guessed_dates(
    db: duckdb.DuckDBPyConnection, reading: CsvReading, columns: list[TableColumn]
) -> list[str]:
    """Says how 01/02/2026 was read when the file itself doesn't settle it."""
    order = date_order(db, reading)
    if order is None:
        return []
    clear = days_after_12(db, reading)
    unclear = [
        column.name
        for column in columns
        if column.data_type in ("DATE", "TIMESTAMP") and column.source_name not in clear
    ]
    if not unclear or clear:
        return []
    return [
        f"The dates in {', '.join(unclear)} were read as {order} ({EXAMPLES[order]})."
    ]


def note_unclear_dots(
    db: duckdb.DuckDBPyConnection, reading: CsvReading, columns: list[TableColumn]
) -> list[str]:
    """Says how 1.234 was read in a file with ";" between its values, as European
    programs write it, when nothing in the file settles it."""
    if reading.has_decimal_commas or _separator(db, reading) != ";":
        return []
    unclear = grouped_by_dots(db, reading)
    if not unclear or has_decimal_dots(db, reading):
        return []
    names = ", ".join(c.name for c in columns if c.source_name in unclear)
    note = (
        f"The dots in {names} were read as decimal points: 1.234 is a little more than "
        "1. If it means 1234, remove the dots and upload the file again."
    )
    return [note]


def _separator(db: duckdb.DuckDBPyConnection, reading: CsvReading) -> str:
    return db.execute(f"SELECT Delimiter FROM {reading.guess}").fetchone()[0]
