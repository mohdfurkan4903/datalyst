"""Tables that were read from a PDF, and checked by a person before they came here."""

import csv
import json
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from uuid import uuid4

from datalyst.connectors.files.csv_files.csv_importer import import_csv
from datalyst.connectors.files.csv_files.reading import ALL_AS_TEXT, WRITTEN_HERE
from datalyst.connectors.files.imported_table import ImportedTable
from datalyst.connectors.files.names import column_names, table_name
from datalyst.core.exceptions import ConfigurationError

MAX_CHECKED_TABLES = 200
MAX_ABOUT = 300
ATTEMPTS = (WRITTEN_HERE, f"{WRITTEN_HERE}{ALL_AS_TEXT}")


@dataclass(frozen=True)
class CheckedTable:
    name: str
    columns: list[str]
    rows: list[list[str]]
    about: str


def import_checked_tables(
    source: Path, filename: str, directory: Path
) -> list[ImportedTable]:
    """``{"tables": [{"name", "columns", "rows", "about"}]}``. All are looked at before the
    first is saved, so that a mistake in one doesn't leave half of them."""
    tables = _read_tables(source, filename)
    _refuse_unusable(tables)
    with tempfile.TemporaryDirectory() as scratch:
        return [
            _import_table(table, Path(scratch), filename, directory) for table in tables
        ]


def _read_tables(source: Path, filename: str) -> list[CheckedTable]:
    try:
        tables = json.loads(source.read_text(encoding="utf-8"))["tables"]
        return [_read_table(table) for table in tables]
    except (ValueError, KeyError, TypeError, RecursionError) as e:
        raise ConfigurationError(
            f"'{filename}' does not hold tables that were read from a PDF."
        ) from e


def _read_table(table: dict[str, Any]) -> CheckedTable:
    return CheckedTable(
        # The suffix keeps a dot in a name from looking like one.
        name=table_name(f"{table['name']}.pdf"),
        columns=column_names(list(table["columns"])),
        rows=[[_cell_text(value) for value in row] for row in table["rows"]],
        about=_cell_text(table.get("about"))[:MAX_ABOUT],
    )


def _cell_text(value: object) -> str:
    if not isinstance(value, str | int | float | None):
        raise TypeError("A value is a text or a number.")
    if value is None:
        return ""
    # Half an emoji, as some PDFs have them, can't be written to a file.
    writable = str(value).encode("utf-8", errors="replace").decode("utf-8")
    return writable.replace("\x00", "").strip()


def _refuse_unusable(tables: list[CheckedTable]) -> None:
    if not tables or len(tables) > MAX_CHECKED_TABLES:
        raise ConfigurationError(
            f"Choose at least one table, and at most {MAX_CHECKED_TABLES}."
        )
    names = [table.name for table in tables]
    for table in tables:
        if names.count(table.name) > 1:
            raise ConfigurationError(
                f"Two tables are called '{table.name}'. Give each its own name."
            )
        if not table.columns or not any(any(row) for row in table.rows):
            raise ConfigurationError(f"The table '{table.name}' has no data rows.")
        if any(len(row) != len(table.columns) for row in table.rows):
            raise ConfigurationError(
                f"Every row of '{table.name}' needs {len(table.columns)} values, "
                "one per column."
            )


def _import_table(
    table: CheckedTable, scratch: Path, filename: str, directory: Path
) -> ImportedTable:
    path = scratch / f"{uuid4().hex}.csv"
    with path.open("w", newline="", encoding="utf-8") as file:
        writer = csv.writer(file, quoting=csv.QUOTE_ALL)
        writer.writerow(table.columns)
        writer.writerows(row for row in table.rows if any(row))
    return import_csv(path, table.name, filename, directory, ATTEMPTS, table.about)
