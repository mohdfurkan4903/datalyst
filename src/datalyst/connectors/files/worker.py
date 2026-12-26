"""Reads a CSV, Excel or Parquet file in a process of its own (core/isolated.py).

Its arguments are the file and the folder; the options are JSON on stdin.
"""

import json
import logging
import subprocess
import sys
import traceback
from dataclasses import asdict
from pathlib import Path
from typing import IO

import duckdb

from datalyst.connectors.files.imported_table import ImportedTable
from datalyst.connectors.files.importer import import_file
from datalyst.connectors.files.writing import NOTHING_TOLD, ToldWriting
from datalyst.core import disk, isolated
from datalyst.core.exceptions import ConfigurationError, DiskFullError, NoRowsError

logger = logging.getLogger(__name__)

SECONDS = 600
MEMORY_BYTES = 8 * 1024**3
# Exit codes, beside isolated.REFUSED.
DISK_FULL_CODE = 4
NO_ROWS_CODE = 5


def read_file(
    source: Path,
    filename: str,
    directory: Path,
    naming: tuple[str, set[str]] | None = None,
    told: ToldWriting = NOTHING_TOLD,
) -> list[ImportedTable]:
    """``import_file``, but away from this process and its keys. ``naming`` is for a
    Google Sheet: its title, and the names of tables that are taken. ``told`` is for a
    CSV file of a series."""
    directory.mkdir(parents=True, exist_ok=True)
    options = {"filename": filename, "told": told}
    if naming:
        options |= {"title": naming[0], "taken": sorted(naming[1])}
    try:
        done = isolated.run(
            "datalyst.connectors.files.worker",
            [str(source.resolve()), str(directory.resolve())],
            options,
            SECONDS,
        )
    except subprocess.TimeoutExpired as e:
        raise ConfigurationError(f"'{filename}' took too long to read.") from e
    if done.returncode == DISK_FULL_CODE:
        raise DiskFullError
    if done.returncode == NO_ROWS_CODE:
        raise NoRowsError(filename)
    if done.returncode == isolated.REFUSED:
        if where := isolated.places(done.stderr)[-1:]:
            logger.info("Reading a file was refused at %s", where)
        raise ConfigurationError(json.loads(done.stdout)["refused"])
    if done.returncode != 0:
        where = isolated.places(done.stderr)[-1:]
        logger.warning("Reading a file failed (%s) at %s", done.returncode, where)
        raise ConfigurationError(
            f"'{filename}' could not be read. It may be damaged or too large."
        )
    return [ImportedTable(**table) for table in json.loads(done.stdout)]


def main(arguments: list[str], answers: IO[bytes]) -> None:
    source, directory = map(Path, arguments)
    isolated.limit(MEMORY_BYTES, read=[source], write=[directory])
    options = json.loads(sys.stdin.read())
    try:
        tables = _read(source, directory, options)
    except NoRowsError:
        sys.exit(NO_ROWS_CODE)
    except (ConfigurationError, OSError, duckdb.Error) as e:
        if disk.is_full(e):
            sys.exit(DISK_FULL_CODE)
        if not isinstance(e, ConfigurationError):
            raise
        if e.__cause__:
            traceback.print_exception(e.__cause__)
        # DuckDB names the file it failed on: where it lies here is no one's business.
        reason = str(e).replace(str(source), options["filename"])
        refused = {"refused": reason.replace(str(directory), "")}
        answers.write(json.dumps(refused).encode())
        sys.exit(isolated.REFUSED)
    answers.write(json.dumps([asdict(table) for table in tables]).encode())


def _read(source: Path, directory: Path, options: dict) -> list[ImportedTable]:
    if "title" not in options:
        return import_file(source, options["filename"], directory, options["told"])
    from datalyst.connectors.files.excel.workbook import import_workbook
    from datalyst.connectors.sheets.names import tab_names

    title, taken = options["title"], set(options["taken"])
    return import_workbook(
        source, title, directory, lambda tabs: tab_names(title, tabs, taken)
    )
