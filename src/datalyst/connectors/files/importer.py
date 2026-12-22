"""Turn an uploaded file (CSV, Excel or Parquet) into Parquet tables that DuckDB can query fast.

Types are read from the data once, here, so every later query and profile sees
real numbers and dates instead of text.
"""

import codecs
import csv
import os
import re
import tempfile
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from uuid import uuid4

import duckdb

from datalyst.connectors.files.amounts import read_amounts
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
    f"{UNEVEN}, all_varchar = true, store_rejects = true",
)
# Whole numbers past 64 bits. DuckDB would round them, and two ids become one.
_BIG = 2**63
_BIG_DIGITS = 38
_SEPARATOR = re.compile(r"[,;|\t]")
_CHUNK = 1024 * 1024


@dataclass(frozen=True)
class ImportedTable:
    name: str
    rows: int
    columns: list[str]
    replaced: bool = False
    # What the person should know about how the file was read.
    notes: list[str] = field(default_factory=list)

    def summary(self) -> dict:
        return {
            "table": self.name,
            "rows": self.rows,
            "columns": self.columns,
            "replaced": self.replaced,
            "notes": self.notes,
        }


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
                    relation, found = _described(db, text, options)
                    original = [name for name, _ in found]
                    names = column_names(original)
                    if len(names) == 1 and _is_blank(db, relation, original[0]):
                        raise ConfigurationError(f"'{filename}' has no data rows.")
                    notes = _extra_values(db, text, relation, original, names)
                    values, names, more = read_amounts(db, relation, found, names)
                    notes += more + _guessed_dates(db, text, relation, found, names)
                    values = [
                        _kept_exact(db, relation, value, kind)
                        for value, (_, kind) in zip(values, found, strict=True)
                    ]
                    select = ", ".join(
                        f"{value} AS {quote(new)}"
                        for value, new in zip(values, names, strict=True)
                    )
                    return publish(
                        db,
                        f"SELECT {select} FROM {relation}",
                        table,
                        names,
                        filename,
                        directory,
                        notes,
                    )
                except duckdb.Error as e:
                    problem = e
            raise ConfigurationError(
                f"Could not read '{filename}' as a CSV file: {brief(problem or '')}"
            )
        finally:
            db.close()


def _described(db, text: Path, options: str) -> tuple[str, list[tuple[str, str]]]:
    """How to read the file, and the names and types of its columns."""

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
    elif not options and _skips_data(db, text):
        # One longer row: DuckDB starts at it and leaves out all rows before.
        relation, found = describe(UNEVEN)
        options = UNEVEN
    if any(row[1] == "VARCHAR" for row in found) and "all_varchar" not in options:
        # "1,5" is one and a half where values are separated by ";".
        european = describe(f"{options}, delim = ';', decimal_separator = ','")
        if [r[0] for r in european[1]] == [r[0] for r in found] and _texts(
            european[1]
        ) < _texts(found):
            relation, found = european
            options = f"{options}, delim = ';', decimal_separator = ','"
    if exact := _big_numbers(db, text, options, relation, found):
        relation, found = describe(f"{options}, types = {exact}")
    return relation, [(row[0], row[1]) for row in found]


def _skips_data(db, text: Path) -> bool:
    """Whether reading would start below rows of data, rather than below a title."""
    delimiter, skipped, header, columns = db.execute(
        "SELECT Delimiter, SkipRows, HasHeader, len(Columns) "
        f"FROM sniff_csv('{literal(text)}')"
    ).fetchone()
    if not skipped or len(delimiter) != 1:
        return False
    with text.open(encoding="utf-8", newline="") as file:
        for row, _ in zip(csv.reader(file, delimiter=delimiter), range(skipped)):
            filled = sum(1 for value in row if value.strip())
            if filled:  # the first line with anything in it: names, or a title
                return filled >= 2 and (not header or filled * 2 >= columns)
    return False


def _kept_exact(db, relation: str, value: str, kind: str) -> str:
    """Parquet has no whole numbers of 128 bits: they'd be saved rounded."""
    if kind not in ("HUGEINT", "UHUGEINT"):
        return value
    fits = db.execute(
        f"SELECT max(length(trim(CAST({value} AS VARCHAR), '-'))) FROM {relation}"
    ).fetchone()[0]
    exact = f"DECIMAL({_BIG_DIGITS}, 0)" if fits <= _BIG_DIGITS else "VARCHAR"
    return f"CAST({value} AS {exact})"


def _big_numbers(
    db, text: Path, options: str, relation: str, found: list[tuple]
) -> str | None:
    """The types that keep whole numbers past 64 bits exact, or None."""
    rounded = [row[0] for row in found if row[1] == "DOUBLE"]
    if not rounded:
        return None
    largest = db.execute(
        f"SELECT {', '.join(f'max(abs({quote(c)}))' for c in rounded)} FROM {relation}"
    ).fetchone()
    rounded = [
        c for c, most in zip(rounded, largest, strict=True) if most and most >= _BIG
    ]
    if not rounded:
        return None
    plain = options.replace(", decimal_separator = ','", "")
    checks = ", ".join(
        f"bool_and(regexp_full_match(trim({quote(c)}), '[+-]?[0-9]+')), "
        f"max(length(trim({quote(c)})))"
        for c in rounded
    )
    answer = db.execute(
        f"SELECT {checks} FROM read_csv('{literal(text)}'{plain}, all_varchar = true)"
    ).fetchone()
    types = [
        f"'{literal(column)}': "
        + (
            f"'DECIMAL({_BIG_DIGITS}, 0)'"
            if answer[2 * i + 1] <= _BIG_DIGITS
            else "'VARCHAR'"
        )
        for i, column in enumerate(rounded)
        if answer[2 * i]
    ]
    return "{" + ", ".join(types) + "}" if types else None


def _extra_values(
    db, text: Path, relation: str, original: list[str], names: list[str]
) -> list[str]:
    """Rows with more values than the first line has names, usually from a comma
    that needed quotes, and rows that could not be read at all."""
    notes = []
    extra = [
        (old, new)
        for position, (old, new) in enumerate(zip(original, names, strict=True))
        if old == f"column{position}"
    ]
    if extra and len(extra) < len(original):
        filled = " OR ".join(f"{quote(old)} IS NOT NULL" for old, _ in extra)
        line, rows = db.execute(
            f"SELECT min(n), count(*) FROM (SELECT *, row_number() OVER () AS n "
            f"FROM {relation}) WHERE {filled}"
        ).fetchone()
        if rows:
            where = ", ".join(new for _, new in extra[:3])
            notes.append(
                f"{_rows(rows)} more values than there are column names, first in row "
                f"{line}. The extra ones are in {where}. If a value has a comma in "
                'it, put it in quotes ("Smith, John") and upload the file again.'
            )
    if "store_rejects" in relation:
        db.execute(f"SELECT count(*) FROM {relation}").fetchone()
        lost = db.execute("SELECT count(DISTINCT line) FROM reject_errors").fetchone()
        if lost[0]:
            notes.append(f"{lost[0]:,} rows could not be read and were left out.")
    return notes


def _rows(count: int) -> str:
    return "1 row has" if count == 1 else f"{count:,} rows have"


def _guessed_dates(
    db, text: Path, relation: str, found: list[tuple], names: list[str]
) -> list[str]:
    """Says how 01/02/2026 was read when the file itself doesn't settle it."""
    dates = [
        (row[0], new)
        for row, new in zip(found, names, strict=True)
        if row[1] == "DATE" or row[1].startswith("TIMESTAMP")
    ]
    if not dates:
        return []
    read_as = db.execute(
        "SELECT coalesce(DateFormat, '') || ' ' || coalesce(TimestampFormat, '') "
        f"FROM sniff_csv('{literal(text)}')"
    ).fetchone()[0]
    day_first = re.search(r"%-?d[/.-]%-?m[/.-]", read_as)
    month_first = re.search(r"%-?m[/.-]%-?d[/.-]", read_as)
    if not (day_first or month_first) or read_as.strip().startswith("%Y"):
        return []
    unclear = [
        new
        for old, new in dates
        if db.execute(
            f"SELECT coalesce(max(day({quote(old)})) <= 12, false) FROM {relation}"
        ).fetchone()[0]
    ]
    if not unclear:
        return []
    order = "day first (31/12/2026)" if day_first else "month first (12/31/2026)"
    return [f"The dates in {', '.join(unclear)} were read as {order}."]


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
    notes: list[str] | None = None,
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
    return ImportedTable(
        name=table, rows=rows, columns=columns, replaced=replaced, notes=notes or []
    )


def literal(path: Path | str) -> str:
    return str(path).replace("'", "''")
