"""Read Excel workbooks (.xlsx, .xlsm) into tables.

Each sheet is written to a typed CSV file and then read back by DuckDB with
those exact types, so text such as the zip code ``02134`` stays text and
numbers and dates stay numbers and dates. Formulas are read as the value Excel
saved with them.
"""

import csv
import tempfile
import zipfile
from collections.abc import Callable
from contextlib import closing
from pathlib import Path

import duckdb
from openpyxl import Workbook, load_workbook

from datalyst.connectors.files.excel.cells import csv_text
from datalyst.connectors.files.excel.sheet import Sheet, read_sheet
from datalyst.connectors.files.imported_table import ImportedTable
from datalyst.connectors.files.names import table_name, unique_names
from datalyst.connectors.files.reading_database import reading_db
from datalyst.connectors.files.sql_text import literal
from datalyst.connectors.files.table_files import publish
from datalyst.core.exceptions import ConfigurationError

MAX_UNPACKED_BYTES = 4 * 1024**3

# Gives the tables' names for the titles of the sheets.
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
            titles = [sheet.title for sheet in sheets]
            names = name_tables(titles) if name_tables else _names(titles, filename)
            return _import_sheets(sheets, names, filename, directory)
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


def _sheets_with_data(workbook: Workbook) -> list[Sheet]:
    visible = [ws for ws in workbook.worksheets if ws.sheet_state == "visible"]
    return [sheet for ws in visible if (sheet := read_sheet(ws)) is not None]


def _names(titles: list[str], filename: str) -> list[str]:
    """One sheet is named after the file; several are named after the sheets."""
    if len(titles) == 1:
        return [table_name(filename)]
    return unique_names(table_name(title) for title in titles)


def _import_sheets(
    sheets: list[Sheet], names: list[str], filename: str, directory: Path
) -> list[ImportedTable]:
    directory = directory.resolve()
    directory.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as made:
        scratch = Path(made).resolve()
        with reading_db(scratch, directory) as db:
            return [
                _import_sheet(db, sheet, name, filename, scratch, directory)
                for name, sheet in zip(names, sheets, strict=True)
            ]


def _import_sheet(
    db: duckdb.DuckDBPyConnection,
    sheet: Sheet,
    table: str,
    filename: str,
    scratch: Path,
    directory: Path,
) -> ImportedTable:
    path = scratch / f"{table}.csv"
    _write_csv(sheet, path)
    columns = ", ".join(
        f"'{name}': '{sql_type}'"
        for name, sql_type in zip(sheet.columns, sheet.types, strict=True)
    )
    select = (
        f"SELECT * FROM read_csv('{literal(path)}', header = true, "
        f"columns = {{{columns}}}, nullstr = '', quote = '\"', escape = '\"')"
    )
    try:
        return publish(
            db, select, table, sheet.columns, f"{filename} ({sheet.title})", directory
        )
    except duckdb.Error as e:
        raise ConfigurationError(
            f"Could not read the sheet '{sheet.title}' in '{filename}': {e}"
        ) from e


def _write_csv(sheet: Sheet, path: Path) -> None:
    with path.open("w", newline="", encoding="utf-8") as file:
        writer = csv.writer(file)
        writer.writerow(sheet.columns)
        for row in sheet.rows():
            writer.writerow(
                [
                    csv_text(value, sql_type)
                    for value, sql_type in zip(row, sheet.types, strict=True)
                ]
            )
