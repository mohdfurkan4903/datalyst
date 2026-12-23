"""Read uploaded Parquet files into tables.

Parquet already carries types, so most columns are copied as they are. The
few kinds the rest of Datalyst can't show or profile well are turned into plain
ones while importing:

- lists, structs, maps and unions become JSON text (still queryable with
  DuckDB's JSON functions);
- timestamps with a time zone become UTC timestamps, so every server reads the
  same values whatever its own time zone;
- second, millisecond and nanosecond timestamps become ordinary timestamps;
- binary columns that hold only text (old Spark and Hive files write strings
  this way) become text;
- anything else unusual, such as all-empty columns, becomes text.
"""

import re
from pathlib import Path

import duckdb

from datalyst.connectors.files.importer import (
    ImportedTable,
    column_names,
    literal,
    publish,
    reading_db,
    table_name,
)
from datalyst.connectors.files.profiling import quote
from datalyst.core.exceptions import ConfigurationError, brief

MAGIC = b"PAR1"
ENCRYPTED_MAGIC = b"PARE"
# A small file can unpack to far more data than it holds; refuse files that
# would take a very long time to import.
MAX_UNCOMPRESSED_BYTES = 20 * 1024**3
COMPRESSION_SUFFIX = re.compile(
    r"\.(snappy|gz|gzip|zstd|zst|lz4|brotli|br)$", re.IGNORECASE
)

KEPT_TYPES = frozenset(
    {
        "BOOLEAN",
        "TINYINT",
        "SMALLINT",
        "INTEGER",
        "BIGINT",
        "HUGEINT",
        "UTINYINT",
        "USMALLINT",
        "UINTEGER",
        "UBIGINT",
        "UHUGEINT",
        "FLOAT",
        "DOUBLE",
        "VARCHAR",
        "DATE",
        "TIME",
        "TIMESTAMP",
        "INTERVAL",
        "UUID",
        "BLOB",
    }
)
TIMESTAMP_TYPES = frozenset({"TIMESTAMP_S", "TIMESTAMP_MS", "TIMESTAMP_NS"})
ZONED_TIMESTAMP = "TIMESTAMP WITH TIME ZONE"
NESTED_PREFIXES = ("STRUCT", "MAP", "UNION")
JSON_TYPES = frozenset({"JSON", "VARIANT"})
# Text never holds these control characters; binary data almost always does.
CONTROL_CHARACTERS = "[\\x00-\\x08\\x0E-\\x1F]"


def parquet_table_name(filename: str) -> str:
    """``sales.snappy.parquet`` is the table ``sales``."""
    path = Path(filename)
    return table_name(COMPRESSION_SUFFIX.sub("", path.stem) + path.suffix)


def import_parquet(source: Path, filename: str, directory: Path) -> ImportedTable:
    check_header(source, filename)
    source, directory = source.resolve(), directory.resolve()
    directory.mkdir(parents=True, exist_ok=True)
    db = reading_db(directory, source.parent)
    relation = f"read_parquet('{literal(source)}')"
    try:
        try:
            size = db.execute(
                "SELECT COALESCE(SUM(total_uncompressed_size), 0) "
                f"FROM parquet_metadata('{literal(source)}')"
            ).fetchone()[0]
            described = db.execute(f"DESCRIBE SELECT * FROM {relation}").fetchall()
        except duckdb.Error as e:
            raise ConfigurationError(
                f"Could not read '{filename}' as a Parquet file. It may be damaged "
                f"or incomplete: {brief(e)}"
            ) from e
        if size > MAX_UNCOMPRESSED_BYTES:
            raise ConfigurationError(
                f"'{filename}' unpacks to about {size / 1024**3:.0f} GB, more than "
                f"the {MAX_UNCOMPRESSED_BYTES // 1024**3} GB Datalyst can import. "
                "Upload fewer rows or columns."
            )
        if not described:
            raise ConfigurationError(f"'{filename}' has no columns.")
        original = [row[0] for row in described]
        types = [str(row[1]) for row in described]
        names = column_names(original)
        text_blobs = _text_blobs(db, relation, original, types)
        select = ", ".join(
            f"{_convert(quote(old), kind, old in text_blobs)} AS {quote(new)}"
            for old, kind, new in zip(original, types, names, strict=True)
        )
        try:
            return publish(
                db,
                f"SELECT {select} FROM {relation}",
                parquet_table_name(filename),
                names,
                filename,
                directory,
            )
        except duckdb.Error as e:
            raise ConfigurationError(
                f"Could not read '{filename}' as a Parquet file: {brief(e)}"
            ) from e
    finally:
        db.close()


def check_header(source: Path, filename: str) -> None:
    """Catch the common mistakes with a clear message before DuckDB reads it."""
    size = source.stat().st_size
    with source.open("rb") as file:
        head = file.read(4)
        file.seek(max(size - 4, 0))
        tail = file.read(4)
    if size == 0:
        raise ConfigurationError(f"'{filename}' is empty.")
    if head == ENCRYPTED_MAGIC or tail == ENCRYPTED_MAGIC:
        raise ConfigurationError(
            f"'{filename}' is an encrypted Parquet file. Upload an unencrypted copy."
        )
    if head != MAGIC:
        raise ConfigurationError(
            f"'{filename}' is not a Parquet file. Check the file, or give it the "
            "right extension (.csv, .xlsx)."
        )
    if size < 12 or tail != MAGIC:
        raise ConfigurationError(
            f"'{filename}' is incomplete: the end of the Parquet file is missing. "
            "Upload it again or export it again."
        )


def _convert(column: str, kind: str, text_blob: bool) -> str:
    upper = kind.upper()
    if upper.endswith("]") or upper.startswith(NESTED_PREFIXES) or upper in JSON_TYPES:
        return f"CAST(to_json({column}) AS VARCHAR)"
    if upper == ZONED_TIMESTAMP:
        return f"timezone('UTC', {column})"
    if upper in TIMESTAMP_TYPES:
        return f"CAST({column} AS TIMESTAMP)"
    if upper == "BLOB" and text_blob:
        return f"decode({column})"
    if upper in KEPT_TYPES or upper.startswith("DECIMAL"):
        return column
    return f"CAST({column} AS VARCHAR)"


def _text_blobs(
    db: duckdb.DuckDBPyConnection,
    relation: str,
    columns: list[str],
    types: list[str],
) -> set[str]:
    """Binary columns whose every value is readable text."""
    blobs = [c for c, kind in zip(columns, types, strict=True) if kind == "BLOB"]
    if not blobs:
        return set()
    checks = ", ".join(
        f"COUNT({quote(c)}) > 0 AND COALESCE(bool_and("
        f"try(decode({quote(c)})) IS NOT NULL "
        f"AND NOT regexp_matches(try(decode({quote(c)})), '{CONTROL_CHARACTERS}')"
        f") FILTER (WHERE {quote(c)} IS NOT NULL), false)"
        for c in blobs
    )
    try:
        found = db.execute(f"SELECT {checks} FROM {relation}").fetchone()
    except duckdb.Error:
        return set()
    return {column for column, text in zip(blobs, found, strict=True) if text}
