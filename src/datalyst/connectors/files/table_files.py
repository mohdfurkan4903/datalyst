"""Each table is one Parquet file, named after the table."""

import json
import os
from pathlib import Path
from uuid import uuid4

import duckdb

from datalyst.connectors.files.imported_table import ImportedTable
from datalyst.connectors.files.sql_text import literal
from datalyst.core.exceptions import ConfigurationError

TABLE_FILE_SUFFIX = ".parquet"
# In the file's own metadata, for what was known about the table and its columns.
ABOUT_KEY = "datalyst"


def publish(
    db: duckdb.DuckDBPyConnection,
    select: str,
    table: str,
    columns: list[str],
    filename: str,
    directory: Path,
    notes: list[str] | None = None,
    about: dict | None = None,
) -> ImportedTable:
    """Write a query's rows as the table's Parquet file, replacing any earlier one
    in a single step so readers never see a half-written file. What is known ``about``
    the table and its columns, such as the currency, is kept in the file."""
    directory.mkdir(parents=True, exist_ok=True)
    # Its own name each time: the same file can be sent twice at once.
    pending = directory / f".{table}.{uuid4().hex}.tmp"
    try:
        db.execute(
            f"COPY ({select}) TO '{literal(pending)}' "
            "(FORMAT parquet, COMPRESSION zstd, "
            f"KV_METADATA {{{ABOUT_KEY}: '{literal(json.dumps(about or {}))}'}})"
        )
        rows = db.execute(
            f"SELECT COUNT(*) FROM read_parquet('{literal(pending)}')"
        ).fetchone()[0]
        if rows == 0:
            raise ConfigurationError(f"'{filename}' has no data rows.")
        final = directory / f"{table}{TABLE_FILE_SUFFIX}"
        replaced = final.exists()
        os.replace(pending, final)
    finally:
        pending.unlink(missing_ok=True)
    return ImportedTable(
        name=table, rows=rows, columns=columns, replaced=replaced, notes=notes or []
    )
