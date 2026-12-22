"""Turn an uploaded file (CSV, Excel or Parquet) into Parquet tables that DuckDB can query fast.

Types are read from the data once, here, so every later query and profile sees
real numbers and dates instead of text.
"""

import codecs
import os
import re
import tempfile
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

import duckdb

from datalyst.connectors.files.connector import TABLE_FILE_SUFFIX
from datalyst.connectors.files.profiling import quote
from datalyst.core.exceptions import ConfigurationError, brief

CSV_SUFFIXES = frozenset({".csv", ".tsv", ".txt"})
EXCEL_SUFFIXES = frozenset({".xlsx", ".xlsm"})
PARQUET_SUFFIXES = frozenset({".parquet", ".parq", ".pq"})
MAX_NAME_LENGTH = 63

# Tried in turn: let DuckDB pick the types, then keep everything as text, then
# also accept rows with too few or too many values, and last leave out rows that
# still can't be read.
UNEVEN = ", null_padding = true, strict_mode = false"
CSV_ATTEMPTS = (
    "",
    ", all_varchar = true",
    UNEVEN,
    f"{UNEVEN}, all_varchar = true",
    f"{UNEVEN}, all_varchar = true, ignore_errors = true",
)
_SEPARATOR = re.compile(r"[,;|\t]")
_CHUNK = 1024 * 1024


@dataclass(frozen=True)
class ImportedTable:
    name: str
    rows: int
    columns: list[str]
    replaced: bool = False


def supported_suffixes() -> frozenset[str]:
    return CSV_SUFFIXES | EXCEL_SUFFIXES | PARQUET_SUFFIXES


def table_name(text: str) -> str:
    """A safe table name from a file name or sheet name."""
    name = _identifier(Path(text).stem)
    if not name or name[0].isdigit():
        name = f"t_{name}" if name else "table"
    return name


def column_names(names: list[str]) -> list[str]:
    """Clean, unique, SQL-friendly column names, in the original order."""
    clean, seen = [], set()
    for position, original in enumerate(names, start=1):
        name = _identifier(str(original))
        if not name:
            name = f"column_{position}"
        elif name[0].isdigit():
            name = f"c_{name}"
        unique, count = name, 1
        while unique in seen:
            count += 1
            unique = f"{name}_{count}"
        seen.add(unique)
        clean.append(unique)
    return clean


def _identifier(text: str) -> str:
    """Lower-case letters and digits, joined by "_". Accents are dropped ("Café" is
    cafe); letters of other scripts stay, or every Hindi column would be nameless."""
    letters = []
    for char in unicodedata.normalize("NFKC", text).lower():
        base = unicodedata.normalize("NFKD", char)[0]
        if base.isascii():
            letters.append(base if base.isalnum() else "_")
        else:  # letters, digits, and the vowel signs that belong to them
            letters.append(char if unicodedata.category(char)[0] in "LNM" else "_")
    name = re.sub(r"_+", "_", "".join(letters)).strip("_")
    # Counted in bytes: it is also the name of a file.
    name = name.encode()[: MAX_NAME_LENGTH * 2].decode(errors="ignore")
    return name[:MAX_NAME_LENGTH].rstrip("_")


def import_file(source: Path, filename: str, directory: Path) -> list[ImportedTable]:
    suffix = Path(filename).suffix.lower()
    if suffix in CSV_SUFFIXES:
        return [import_csv(source, table_name(filename), filename, directory)]
    if suffix in EXCEL_SUFFIXES:
        from datalyst.connectors.files.excel import import_workbook

        return import_workbook(source, filename, directory)
    if suffix in PARQUET_SUFFIXES:
        from datalyst.connectors.files.parquet import import_parquet

        return [import_parquet(source, filename, directory)]
    if suffix in (".sqlite", ".sqlite3", ".db", ".db3"):
        raise ConfigurationError(
            f"'{filename}' is a whole database. Upload it as a new source of its own."
        )
    if suffix == ".xls":
        raise ConfigurationError(
            f"'{filename}' is an old Excel format. Save it as .xlsx and upload that."
        )
    allowed = ", ".join(sorted(supported_suffixes()))
    raise ConfigurationError(f"Cannot read '{filename}'. Upload one of: {allowed}.")


def import_csv(
    source: Path, table: str, filename: str, directory: Path
) -> ImportedTable:
    db = duckdb.connect(":memory:")
    problem: duckdb.Error | None = None
    with tempfile.TemporaryDirectory() as scratch:
        text = _as_utf8(source, Path(scratch), filename)
        try:
            for options in CSV_ATTEMPTS:
                try:
                    relation, original = _described(db, text, options)
                    names = column_names(original)
                    select = ", ".join(
                        f"{quote(old)} AS {quote(new)}"
                        for old, new in zip(original, names, strict=True)
                    )
                    if len(names) == 1 and _is_blank(db, relation, original[0]):
                        raise ConfigurationError(f"'{filename}' has no data rows.")
                    return publish(
                        db,
                        f"SELECT {select} FROM {relation}",
                        table,
                        names,
                        filename,
                        directory,
                    )
                except duckdb.Error as e:
                    problem = e
            raise ConfigurationError(
                f"Could not read '{filename}' as a CSV file: {brief(problem or '')}"
            )
        finally:
            db.close()


def _described(db, text: Path, options: str) -> tuple[str, list[str]]:
    """How to read the file, and the names of its columns."""

    def describe(more: str) -> tuple[str, list[tuple]]:
        relation = f"read_csv('{literal(text)}'{more})"
        found = db.execute(f"DESCRIBE SELECT * FROM {relation}").fetchall()
        return relation, found

    relation, found = describe(options)
    if len(found) == 1 and _SEPARATOR.search(found[0][0]) and not options:
        # Rows of different lengths: DuckDB takes each line as one value.
        uneven = describe(UNEVEN)
        if len(uneven[1]) > 1:
            relation, found = uneven
            options = UNEVEN
    if any(row[1] == "VARCHAR" for row in found) and "all_varchar" not in options:
        # "1,5" is one and a half where values are separated by ";".
        european = describe(f"{options}, delim = ';', decimal_separator = ','")
        if [r[0] for r in european[1]] == [r[0] for r in found] and _texts(
            european[1]
        ) < _texts(found):
            relation, found = european
    return relation, [row[0] for row in found]


def _texts(described: list[tuple]) -> int:
    return sum(1 for row in described if row[1] == "VARCHAR")


def _is_blank(db, relation: str, column: str) -> bool:
    return not db.execute(
        f"SELECT count(*) FROM {relation} "
        f"WHERE trim(CAST({quote(column)} AS VARCHAR)) <> ''"
    ).fetchone()[0]


def _as_utf8(source: Path, scratch: Path, filename: str) -> Path:
    """The file itself, or a copy in UTF-8 when it is in Excel's "Unicode text"
    (UTF-16) or in the older Windows encoding."""
    with source.open("rb") as file:
        start = file.read(_CHUNK)
    encoding = "cp1252"
    if start[:2] in (codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE):
        encoding = "utf-16"
    elif _is_utf8(source):
        return source
    elif b"\x00" in start:
        raise ConfigurationError(
            f"'{filename}' is not a text file. Upload a CSV, Excel or Parquet file."
        )
    copy = scratch / "utf8.csv"
    with (
        source.open(encoding=encoding, errors="replace", newline="") as old,
        copy.open("w", encoding="utf-8", newline="") as new,
    ):
        while chunk := old.read(_CHUNK):
            new.write(chunk)
    return copy


def _is_utf8(source: Path) -> bool:
    decoder = codecs.getincrementaldecoder("utf-8")()
    try:
        with source.open("rb") as file:
            while chunk := file.read(_CHUNK):
                decoder.decode(chunk)
        decoder.decode(b"", final=True)
    except UnicodeDecodeError:
        return False
    return True


def publish(
    db: duckdb.DuckDBPyConnection,
    select: str,
    table: str,
    columns: list[str],
    filename: str,
    directory: Path,
) -> ImportedTable:
    """Write a query's rows as the table's Parquet file, replacing any earlier one
    in a single step so readers never see a half-written file."""
    directory.mkdir(parents=True, exist_ok=True)
    # Its own name each time: the same file can be sent twice at once.
    pending = directory / f".{table}.{uuid4().hex}.tmp"
    try:
        db.execute(
            f"COPY ({select}) TO '{literal(pending)}' "
            "(FORMAT parquet, COMPRESSION zstd)"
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
    return ImportedTable(name=table, rows=rows, columns=columns, replaced=replaced)


def literal(path: Path | str) -> str:
    return str(path).replace("'", "''")
