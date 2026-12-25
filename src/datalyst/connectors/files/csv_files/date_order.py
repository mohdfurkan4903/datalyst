"""Tells 31/12/2026 from 12/31/2026. DuckDB finds an order for dates and one for times,
each by itself, and takes the day for first when neither would be wrong."""

import re
from dataclasses import replace

import duckdb

from datalyst.connectors.files.csv_files.reading import (
    ALL_AS_TEXT,
    CsvReading,
    with_types,
)
from datalyst.connectors.files.sql_text import literal, quote
from datalyst.connectors.files.writing import DateOrder

_DAY_FIRST = re.compile(r"(%-?d)([/.-])(%-?m)(?=[/.-])")
_MONTH_FIRST = re.compile(r"(%-?m)([/.-])(%-?d)(?=[/.-])")
# The option of read_csv for each type of column.
_OPTIONS = {"DATE": "dateformat", "TIMESTAMP": "timestampformat"}
_MONTH_FIRST_TIMES = (
    "%m/%d/%Y %H:%M:%S",
    "%m-%d-%Y %H:%M:%S",
    "%m.%d.%Y %H:%M:%S",
)
_ROWS_TRIED = 100


def with_one_date_order(
    db: duckdb.DuckDBPyConnection, reading: CsvReading, told: DateOrder | None
) -> CsvReading:
    """The order that a day after the 12th proves holds for the whole file. If there is
    no such day, the one that was ``told`` does."""
    reading = _with_month_first_times(db, reading)
    formats = _formats(db, reading)
    proven = {
        _order(written)
        for data_type, written in formats.items()
        if days_after_12(db, reading, data_type)
    }
    if len(proven) > 1 or not (proven or told):
        return reading
    order = proven.pop() if proven else told
    swapped = "".join(
        f", {_OPTIONS[data_type]} = '{literal(_swapped(written))}'"
        for data_type, written in formats.items()
        if _order(written) != order
    )
    return replace(reading, options=f"{reading.options}{swapped}")


def _with_month_first_times(
    db: duckdb.DuckDBPyConnection, reading: CsvReading
) -> CsvReading:
    """DuckDB knows 14/02/2026 10:30:00, but leaves 02/14/2026 10:30:00 as text."""
    names = [c.name for c in reading.columns if c.data_type == "VARCHAR"]
    if ALL_AS_TEXT in reading.options or not names:
        return reading
    if any(column.data_type == "TIMESTAMP" for column in reading.columns):
        return reading
    for written in _MONTH_FIRST_TIMES:
        checks = " OR ".join(
            f"bool_and(try_strptime({quote(name)}, '{written}') IS NOT NULL) "
            f"FILTER ({quote(name)} IS NOT NULL)"
            for name in names
        )
        first_rows = f"(SELECT * FROM {reading.as_text} LIMIT {_ROWS_TRIED})"
        if db.execute(f"SELECT {checks} FROM {first_rows}").fetchone()[0]:
            options = f"{reading.options}, timestampformat = '{written}'"
            return with_types(db, replace(reading, options=options), reading.types)
    return reading


def date_order(db: duckdb.DuckDBPyConnection, reading: CsvReading) -> DateOrder | None:
    """None if there are no dates, or none that can be taken for others, such as
    2026-12-31."""
    orders = [_order(written) for written in _formats(db, reading).values()]
    return orders[0] if orders else None


def days_after_12(
    db: duckdb.DuckDBPyConnection, reading: CsvReading, data_type: str = ""
) -> list[str]:
    """The columns, all or of one type, with a date that can be read in one way only."""
    names = [
        column.name
        for column in reading.columns
        if column.data_type in _OPTIONS and data_type in ("", column.data_type)
    ]
    if not names:
        return []
    checks = ", ".join(f"max(day({quote(name)})) > 12" for name in names)
    found = db.execute(f"SELECT {checks} FROM {reading.relation}").fetchone()
    return [name for name, is_after in zip(names, found, strict=True) if is_after]


def _formats(db: duckdb.DuckDBPyConnection, reading: CsvReading) -> dict[str, str]:
    """By the type of the columns, those with a day and a month to mix up."""
    types = {column.data_type for column in reading.columns} & _OPTIONS.keys()
    if not types:
        return {}
    dates, times = db.execute(
        f"SELECT DateFormat, TimestampFormat FROM {reading.guess}"
    ).fetchone()
    written = {"DATE": dates or "", "TIMESTAMP": times or ""}
    return {t: written[t] for t in _OPTIONS if t in types and _order(written[t])}


def _order(written: str) -> DateOrder | None:
    if _DAY_FIRST.match(written):
        return "day first"
    if _MONTH_FIRST.match(written):
        return "month first"
    return None


def _swapped(written: str) -> str:
    pattern = _DAY_FIRST if _DAY_FIRST.match(written) else _MONTH_FIRST
    return pattern.sub(r"\3\2\1", written, count=1)
