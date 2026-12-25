import duckdb

from datalyst.connectors.files.csv_files.date_order import date_order, days_after_12
from datalyst.connectors.files.csv_files.decimal_commas import (
    has_decimal_commas,
    has_decimal_dots,
    may_have_other_marks,
)
from datalyst.connectors.files.csv_files.reading import CsvReading
from datalyst.connectors.files.writing import Writing


def find_writing(db: duckdb.DuckDBPyConnection, reading: CsvReading) -> Writing:
    dates = date_order(db, reading)
    has_dots = has_decimal_dots(db, reading)
    if reading.has_decimal_commas:
        numbers, is_proven = "comma", has_decimal_commas(db, reading)
    elif has_dots or may_have_other_marks(db, reading):
        numbers, is_proven = "dot", has_dots
    else:
        numbers, is_proven = None, False
    return Writing(
        dates=dates,
        dates_proven=dates is not None and bool(days_after_12(db, reading)),
        numbers=numbers,
        numbers_proven=is_proven,
    )
