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

from datalyst.connectors.files.imported_table import ImportedTable
from datalyst.connectors.files.names import column_names, table_name
from datalyst.connectors.files.reading_database import reading_db
from datalyst.connectors.files.source_columns import SourceColumn, describe_columns
from datalyst.connectors.files.sql_text import literal, quote
from datalyst.connectors.files.table_files import publish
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
    relation = f"read_parquet('{literal(source)}')"
    with reading_db(directory, source.parent) as db:
        columns = _read_columns(db, source, relation, filename)
        names = column_names([column.name for column in columns])
        text_blobs = _text_blobs(db, relation, columns)
        selected = ", ".join(
            f"{_plain_value(column, column.name in text_blobs)} AS {quote(name)}"
            for column, name in zip(columns, names, strict=True)
        )
        try:
            return publish(
                db,
                f"SELECT {selected} FROM {relation}",
                parquet_table_name(filename),
                names,
                filename,
                directory,
            )
        except duckdb.Error as e:
            raise ConfigurationError(
                f"Could not read '{filename}' as a Parquet file: {brief(e)}"
            ) from e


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


def _read_columns(
    db: duckdb.DuckDBPyConnection, source: Path, relation: str, filename: str
) -> list[SourceColumn]:
    """Refuses a file that is damaged, too large or without columns."""
    try:
        size = db.execute(
            "SELECT COALESCE(SUM(total_uncompressed_size), 0) "
            f"FROM parquet_metadata('{literal(source)}')"
        ).fetchone()[0]
        columns = describe_columns(db, relation)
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
    if not columns:
        raise ConfigurationError(f"'{filename}' has no columns.")
    return columns


def _text_blobs(
    db: duckdb.DuckDBPyConnection, relation: str, columns: list[SourceColumn]
) -> set[str]:
    """The names of binary columns whose every value is readable text."""
    blobs = [column.name for column in columns if column.data_type == "BLOB"]
    if not blobs:
        return set()
    checks = ", ".join(_is_text_sql(quote(name)) for name in blobs)
    try:
        answer = db.execute(f"SELECT {checks} FROM {relation}").fetchone()
    except duckdb.Error:
        return set()
    return {name for name, is_text in zip(blobs, answer, strict=True) if is_text}


def _is_text_sql(blob: str) -> str:
    return (
        f"COUNT({blob}) > 0 AND COALESCE(bool_and("
        f"try(decode({blob})) IS NOT NULL "
        f"AND NOT regexp_matches(try(decode({blob})), '{CONTROL_CHARACTERS}')"
        f") FILTER (WHERE {blob} IS NOT NULL), false)"
    )


def _plain_value(column: SourceColumn, is_text_blob: bool) -> str:
    """The SQL for a column's values in a type the rest of Datalyst can show."""
    value, data_type = quote(column.name), column.data_type.upper()
    is_list = data_type.endswith("]")
    if is_list or data_type.startswith(NESTED_PREFIXES) or data_type in JSON_TYPES:
        return f"CAST(to_json({value}) AS VARCHAR)"
    if data_type == ZONED_TIMESTAMP:
        return f"timezone('UTC', {value})"
    if data_type in TIMESTAMP_TYPES:
        return f"CAST({value} AS TIMESTAMP)"
    if data_type == "BLOB" and is_text_blob:
        return f"decode({value})"
    if data_type in KEPT_TYPES or data_type.startswith("DECIMAL"):
        return value
    return f"CAST({value} AS VARCHAR)"
