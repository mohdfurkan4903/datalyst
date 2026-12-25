"""Turn an uploaded file (CSV, Excel or Parquet) into Parquet tables that DuckDB can query fast.

Types are read from the data once, here, so every later query and profile sees
real numbers and dates instead of text.
"""

from pathlib import Path

from datalyst.connectors.files.checked_tables import import_checked_tables
from datalyst.connectors.files.csv_files.csv_importer import import_csv
from datalyst.connectors.files.file_types import (
    CHECKED_SUFFIX,
    CSV_SUFFIXES,
    EXCEL_SUFFIXES,
    PARQUET_SUFFIXES,
    supported_suffixes,
)
from datalyst.connectors.files.imported_table import ImportedTable
from datalyst.connectors.files.names import table_name
from datalyst.connectors.files.parquet import import_parquet
from datalyst.connectors.files.writing import NOTHING_TOLD, ToldWriting
from datalyst.core.exceptions import ConfigurationError


def import_file(
    source: Path, filename: str, directory: Path, told: ToldWriting = NOTHING_TOLD
) -> list[ImportedTable]:
    if filename.lower().endswith(CHECKED_SUFFIX):
        return import_checked_tables(source, filename, directory)
    suffix = Path(filename).suffix.lower()
    if suffix in CSV_SUFFIXES:
        table = table_name(filename)
        return [import_csv(source, table, filename, directory, told=told)]
    if suffix in EXCEL_SUFFIXES:
        # Only when it is needed: openpyxl takes a third of a second to load.
        from datalyst.connectors.files.excel.workbook import import_workbook

        return import_workbook(source, filename, directory)
    if suffix in PARQUET_SUFFIXES:
        return [import_parquet(source, filename, directory)]
    raise ConfigurationError(_why_refused(filename, suffix))


def _why_refused(filename: str, suffix: str) -> str:
    match suffix:
        case ".pdf":
            return (
                f"The tables in '{filename}' have to be checked before they are added. "
                "Read them with POST /api/pdf/tables, then upload the ones you approve."
            )
        case ".sqlite" | ".sqlite3" | ".db" | ".db3":
            return (
                f"'{filename}' is a whole database. Upload it as a new source of its "
                "own."
            )
        case ".xls":
            return (
                f"'{filename}' is an old Excel format. Save it as .xlsx and upload "
                "that."
            )
    allowed = ", ".join(sorted(supported_suffixes()))
    return f"Cannot read '{filename}'. Upload one of: {allowed}."
