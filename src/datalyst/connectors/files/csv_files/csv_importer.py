import re
import tempfile
from dataclasses import dataclass, replace
from pathlib import Path

import duckdb

from datalyst.connectors.files.csv_files.amounts import read_amounts
from datalyst.connectors.files.csv_files.encoding import in_utf8
from datalyst.connectors.files.csv_files.find_writing import find_writing
from datalyst.connectors.files.csv_files.layout import find_layout
from datalyst.connectors.files.csv_files.notes import (
    note_extra_values,
    note_guessed_dates,
    note_lost_rows,
    note_unclear_dots,
)
from datalyst.connectors.files.csv_files.reading import (
    ALL_AS_TEXT,
    GUESS_FROM_ALL_ROWS,
    GUESS_FROM_FIRST_ROWS,
    LEAVE_OUT_UNREADABLE_ROWS,
    LONGEST_ROW,
    UNEVEN_ROWS,
    CsvReading,
    CsvText,
)
from datalyst.connectors.files.csv_files.table_column import TableColumn, table_columns
from datalyst.connectors.files.csv_files.whole_numbers import exact_value
from datalyst.connectors.files.imported_table import ImportedTable
from datalyst.connectors.files.reading_database import reading_db
from datalyst.connectors.files.sql_text import quote
from datalyst.connectors.files.table_files import publish
from datalyst.connectors.files.writing import NOTHING_TOLD, ToldWriting
from datalyst.core import disk
from datalyst.core.exceptions import ConfigurationError, brief

# Tried in turn: let DuckDB guess from the first rows, then from all of them, then
# keep everything as text, then also accept rows with too few or too many values, and
# last leave out rows that still can't be read.
CSV_ATTEMPTS = (
    GUESS_FROM_FIRST_ROWS,
    GUESS_FROM_ALL_ROWS,
    f"{GUESS_FROM_ALL_ROWS}{ALL_AS_TEXT}",
    f"{GUESS_FROM_ALL_ROWS}{UNEVEN_ROWS}",
    f"{GUESS_FROM_ALL_ROWS}{UNEVEN_ROWS}{ALL_AS_TEXT}",
    f"{GUESS_FROM_ALL_ROWS}{UNEVEN_ROWS}{ALL_AS_TEXT}{LEAVE_OUT_UNREADABLE_ROWS}",
)
_ROW_TOO_LONG = re.compile(r"Maximum line size of \d+ bytes exceeded")


@dataclass(frozen=True)
class _Import:
    table: str
    filename: str
    directory: Path
    about: str  # the table, in words
    told: ToldWriting


class _RowTooLongError(Exception):
    """For DuckDB's own limit, or the one it was given. The cause is its error."""


def import_csv(
    source: Path,
    table: str,
    filename: str,
    directory: Path,
    attempts: tuple[str, ...] = CSV_ATTEMPTS,
    about: str = "",
    told: ToldWriting = NOTHING_TOLD,
) -> ImportedTable:
    source, directory = source.resolve(), directory.resolve()
    directory.mkdir(parents=True, exist_ok=True)
    wanted = _Import(table, filename, directory, about, told)
    with tempfile.TemporaryDirectory() as made:
        scratch = Path(made).resolve()
        with reading_db(scratch, source.parent, directory) as db:
            path = in_utf8(source, scratch, filename)
            try:
                return _import_text(db, CsvText(path), attempts, wanted)
            except _RowTooLongError:
                longest_row = min(path.stat().st_size + 1, LONGEST_ROW)
            # Again from the start, or the row would be left out.
            text = CsvText(path, longest_row)
            try:
                return _import_text(db, text, attempts, wanted)
            except _RowTooLongError as e:
                raise ConfigurationError(
                    f"'{filename}' has a row that is longer than "
                    f"{LONGEST_ROW // 1024**2} MB."
                ) from e.__cause__


def _import_text(
    db: duckdb.DuckDBPyConnection,
    text: CsvText,
    attempts: tuple[str, ...],
    wanted: _Import,
) -> ImportedTable:
    problem = ""
    for options in attempts:
        try:
            return _save(db, find_layout(db, text, options, wanted.told), wanted)
        except duckdb.Error as e:
            if _ROW_TOO_LONG.search(str(e)):
                raise _RowTooLongError from e
            if disk.is_full(e):  # another attempt would blame the file
                raise
            problem = brief(e)
    raise ConfigurationError(
        f"Could not read '{wanted.filename}' as a CSV file: {problem}"
    )


def _save(
    db: duckdb.DuckDBPyConnection, reading: CsvReading, wanted: _Import
) -> ImportedTable:
    columns = table_columns(reading.columns)
    if len(columns) == 1 and _is_blank(db, reading.relation, columns[0]):
        raise ConfigurationError(f"'{wanted.filename}' has no data rows.")
    notes = note_extra_values(db, reading, columns) + note_lost_rows(db, reading)
    # Changes some columns: what follows has to see their new names and values.
    notes += read_amounts(db, reading, columns)
    notes += note_guessed_dates(db, reading, columns)
    notes += note_unclear_dots(db, reading, columns)
    for column in columns:
        column.value = exact_value(db, reading.relation, column)
    selected = ", ".join(
        f"{column.value} AS {quote(column.name)}" for column in columns
    )
    imported = publish(
        db,
        f"SELECT {selected} FROM {reading.relation}",
        wanted.table,
        [column.name for column in columns],
        wanted.filename,
        wanted.directory,
        notes,
        {
            "table": wanted.about,
            "columns": {c.name: f"In {c.currency}" for c in columns if c.currency},
        },
    )
    return replace(imported, writing=find_writing(db, reading))


def _is_blank(
    db: duckdb.DuckDBPyConnection, relation: str, column: TableColumn
) -> bool:
    filled_rows = db.execute(
        f"SELECT count(*) FROM {relation} "
        f"WHERE trim(CAST({quote(column.source_name)} AS VARCHAR)) <> ''"
    ).fetchone()[0]
    return filled_rows == 0
