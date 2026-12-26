"""Read Excel workbooks (.xlsx, .xlsm) into tables.

Each table is written to a typed CSV file and then read back by DuckDB with
those exact types, so text such as the zip code ``02134`` stays text and
numbers and dates stay numbers and dates. Formulas are read as the value Excel
saved with them.
"""

import csv
import tempfile
import zipfile
from collections.abc import Callable
from contextlib import closing
from dataclasses import replace
from pathlib import Path

import duckdb
from openpyxl import Workbook, load_workbook

from datalyst.connectors.files.excel.cells import csv_text
from datalyst.connectors.files.excel.sheet import SheetTable, read_sheet
from datalyst.connectors.files.imported_table import ImportedTable
from datalyst.connectors.files.names import (
    numbered_table_name,
    table_name,
    unique_names,
)
from datalyst.connectors.files.reading_database import reading_db
from datalyst.connectors.files.sql_text import literal
from datalyst.connectors.files.table_files import publish
from datalyst.core.exceptions import ConfigurationError

MAX_UNPACKED_BYTES = 4 * 1024**3

# Gives the tables' names for their titles: those of the sheets.
NameTables = Callable[[list[str]], list[str]]


def import_workbook(
    source: Path,
    filename: str,
    directory: Path,
    name_tables: NameTables | None = None,
) -> list[ImportedTable]:
    try:
        _check_size(source, filename)
        with closing(load_workbook(source, read_only=True, data_only=True)) as workbook:
            sheets = _sheets_with_data(workbook)
            if not sheets:
                raise ConfigurationError(f"'{filename}' has no data rows.")
            tables = [table for sheet in sheets for table in sheet]
            if name_tables:
                names = name_tables([table.title for table in tables])
            else:
                names = _names(sheets, filename)
            imported = _import_tables(tables, names, filename, directory)
            return _with_places(imported, has_one_sheet=len(sheets) == 1)
    except (ConfigurationError, MemoryError):
        raise
    except Exception as e:
        # A damaged file fails in as many ways as its parts can: the zip archive,
        # the XML in it, a date or a number in that.
        raise ConfigurationError(
            f"Could not read '{filename}' as an Excel workbook. It may be damaged "
            "or protected with a password."
        ) from e


def _check_size(source: Path, filename: str) -> None:
    """A workbook is a zip file: a small one can unpack to more than fits."""
    with zipfile.ZipFile(source) as packed:
        size = sum(part.file_size for part in packed.infolist())
    if size > MAX_UNPACKED_BYTES:
        raise ConfigurationError(
            f"'{filename}' unpacks to about {size / 1024**3:.0f} GB, more than the "
            f"{MAX_UNPACKED_BYTES // 1024**3} GB Datalyst can import."
        )


def _sheets_with_data(workbook: Workbook) -> list[list[SheetTable]]:
    """The tables of each."""
    visible = [ws for ws in workbook.worksheets if ws.sheet_state == "visible"]
    return [tables for ws in visible if (tables := read_sheet(ws))]


def _names(sheets: list[list[SheetTable]], filename: str) -> list[str]:
    """One sheet is named after the file; several are named after the sheets."""
    if len(sheets) == 1:
        name, others = table_name(filename), range(2, len(sheets[0]) + 1)
        return [name, *(numbered_table_name(name, number) for number in others)]
    return unique_names(table_name(table.title) for sheet in sheets for table in sheet)


def _with_places(
    tables: list[ImportedTable], has_one_sheet: bool
) -> list[ImportedTable]:
    if not has_one_sheet:
        return [replace(table, place=table.name) for table in tables]
    others = enumerate(tables[1:], start=2)
    return [tables[0], *(replace(t, place=str(number)) for number, t in others)]


def _import_tables(
    tables: list[SheetTable], names: list[str], filename: str, directory: Path
) -> list[ImportedTable]:
    directory = directory.resolve()
    directory.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as made:
        scratch = Path(made).resolve()
        with reading_db(scratch, directory) as db:
            return [
                _import_table(db, table, name, filename, scratch, directory)
                for name, table in zip(names, tables, strict=True)
            ]


def _import_table(
    db: duckdb.DuckDBPyConnection,
    table: SheetTable,
    name: str,
    filename: str,
    scratch: Path,
    directory: Path,
) -> ImportedTable:
    path = scratch / f"{name}.csv"
    _write_csv(table, path)
    columns = ", ".join(
        f"'{column}': '{sql_type}'"
        for column, sql_type in zip(table.columns, table.types, strict=True)
    )
    select = (
        f"SELECT * FROM read_csv('{literal(path)}', header = true, "
        f"columns = {{{columns}}}, nullstr = '', quote = '\"', escape = '\"')"
    )
    try:
        return publish(
            db,
            select,
            name,
            table.columns,
            f"{filename} ({table.title})",
            directory,
            table.notes,
        )
    except duckdb.Error as e:
        raise ConfigurationError(
            f"Could not read the sheet '{table.title}' in '{filename}': {e}"
        ) from e


def _write_csv(table: SheetTable, path: Path) -> None:
    with path.open("w", newline="", encoding="utf-8") as file:
        writer = csv.writer(file)
        writer.writerow(table.columns)
        for row in table.rows():
            writer.writerow(
                [
                    csv_text(value, sql_type)
                    for value, sql_type in zip(row, table.types, strict=True)
                ]
            )
