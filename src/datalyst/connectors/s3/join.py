"""Makes one table of several files, in a process of its own (core/isolated.py): what
was read from a bucket is not opened by the server.

Its arguments are the folder of the parts and that of the tables; the join is JSON on
stdin."""

import json
import logging
import subprocess
import sys
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import IO

import duckdb

from datalyst.connectors.files.reading_database import reading_db
from datalyst.connectors.files.sql_text import literal, quote
from datalyst.connectors.files.table_files import ABOUT_KEY, publish
from datalyst.core import isolated
from datalyst.core.exceptions import ConfigurationError

logger = logging.getLogger(__name__)

SECONDS = 600
MEMORY_BYTES = 8 * 1024**3


@dataclass
class Join:
    name: str
    files: list[str]
    values: list[list[str]]  # for each file, those of the added columns
    types: list[str]  # of the added columns
    columns: list[str]
    added: list[str]
    about: str


def join_files(join: Join, parts: Path, directory: Path) -> None:
    """Writes the table's Parquet file to ``directory``."""
    problem = f"The files of the table '{join.name}' could not be put together."
    try:
        done = isolated.run(
            "datalyst.connectors.s3.join",
            [str(parts.resolve()), str(directory.resolve())],
            asdict(join),
            SECONDS,
        )
    except subprocess.TimeoutExpired as e:
        raise ConfigurationError(f"{problem} It took too long.") from e
    if done.returncode != 0:
        where = isolated.places(done.stderr)[-1:]
        logger.warning("Joining files failed (%s) at %s", done.returncode, where)
        raise ConfigurationError(problem)


def main(arguments: list[str], _: IO[bytes]) -> None:
    parts, directory = map(Path, arguments)
    isolated.limit(MEMORY_BYTES, read=[parts], write=[directory])
    _join(Join(**json.loads(sys.stdin.read())), parts, directory)


def _join(join: Join, parts: Path, directory: Path) -> None:
    with reading_db(directory, parts) as db:
        db.execute("CREATE TABLE _files (_path VARCHAR, _values VARCHAR[])")
        db.executemany(
            "INSERT INTO _files VALUES (?, ?)",
            [
                [path, values]
                for path, values in zip(join.files, join.values, strict=True)
            ],
        )
        listed_files = ", ".join(f"'{literal(path)}'" for path in join.files)
        about: dict = {"columns": _read_known_about_columns(db, listed_files)}
        if join.about:
            about["table"] = join.about
        publish(
            db,
            _select_sql(join, listed_files),
            join.name,
            [*join.columns, *join.added],
            join.name,
            directory,
            about=about,
        )


def _select_sql(join: Join, listed_files: str) -> str:
    """The rows of all files, each with the values of its file in added columns."""
    added = [
        f"CAST(f._values[{position}] AS {sql_type}) AS {quote(name)}"
        for position, (name, sql_type) in enumerate(
            zip(join.added, join.types, strict=True), start=1
        )
    ]
    return (
        f"SELECT {', '.join(['t.* EXCLUDE (_path)', *added])} "
        f"FROM read_parquet([{listed_files}], union_by_name = true, "
        "filename = '_path') t JOIN _files f USING (_path)"
    )


def _read_known_about_columns(
    db: duckdb.DuckDBPyConnection, listed_files: str
) -> dict[str, str]:
    """What was known about the columns, such as the currency, if it is the same in
    every file."""
    rows = db.execute(
        f"SELECT decode(value) FROM parquet_kv_metadata([{listed_files}]) "
        f"WHERE decode(key) = '{ABOUT_KEY}'"
    ).fetchall()
    known_by_file = [json.loads(value).get("columns") or {} for (value,) in rows]
    if not known_by_file:
        return {}
    return {
        column: known
        for column, known in known_by_file[0].items()
        if all(other.get(column) == known for other in known_by_file)
    }
