from dataclasses import dataclass, field, replace
from pathlib import Path

import duckdb

from datalyst.connectors.files.source_columns import SourceColumn, describe_columns
from datalyst.connectors.files.sql_text import literal

# Options of DuckDB's read_csv. Each starts with a comma, so they can be joined.
ALL_AS_TEXT = ", all_varchar = true"
# DuckDB guesses separators, quotes and types from the first 20,000 rows or so.
GUESS_FROM_FIRST_ROWS = ""
GUESS_FROM_ALL_ROWS = ", sample_size = -1"
# Line breaks inside quotes can't be read in parallel while short rows are filled up.
UNEVEN_ROWS = ", null_padding = true, strict_mode = false, parallel = false"
DOUBLE_QUOTES = ", quote = '\"', escape = '\"'"
LEAVE_OUT_UNREADABLE_ROWS = ", store_rejects = true"
SEMICOLONS = ", delim = ';'"
DECIMAL_COMMA = ", decimal_separator = ','"
# A file written here: the first row has the names, whatever the values look like.
WRITTEN_HERE = f", header = true, delim = ','{DOUBLE_QUOTES}"

# DuckDB stops at a row of more than 2 MB unless told otherwise.
LONGEST_ROW = 64 * 1024 * 1024


@dataclass(frozen=True)
class CsvText:
    """A CSV file in UTF-8, and the longest row to expect in it."""

    path: Path
    longest_row: int | None = None  # None: as long as DuckDB expects by itself

    @property
    def arguments(self) -> str:
        """The first arguments of read_csv and sniff_csv."""
        path = f"'{literal(self.path)}'"
        if self.longest_row is None:
            return path
        return f"{path}, max_line_size = {self.longest_row}"


@dataclass(frozen=True)
class CsvReading:
    """One way to read a CSV file, and the columns it gives."""

    text: CsvText
    options: str
    columns: list[SourceColumn]
    layout: str = ""  # the options that leave nothing to guess, once they are known
    text_layout: str = ""  # the same, with all columns as text
    # Those that differ from what DuckDB guesses, by the name of the column.
    types: dict[str, str] = field(default_factory=dict)
    has_decimal_commas: bool = False  # the file is written like 1.234,50

    @property
    def relation(self) -> str:
        return _read_csv(self.text, self.layout or f"{self.options}{self._typed}")

    @property
    def as_text(self) -> str:
        """All values the way they are written in the file."""
        if self.text_layout:
            return _read_csv(self.text, self.text_layout)
        options = self.options.replace(DECIMAL_COMMA, "").replace(ALL_AS_TEXT, "")
        return _read_csv(self.text, f"{options}{ALL_AS_TEXT}")

    @property
    def _typed(self) -> str:
        listed = ", ".join(f"'{literal(c)}': '{t}'" for c, t in self.types.items())
        return f", types = {{{listed}}}" if listed else ""

    @property
    def guess(self) -> str:
        """The table function that says how DuckDB reads the file."""
        return f"sniff_csv({self.text.arguments}{self.options})"


def read_with(db: duckdb.DuckDBPyConnection, text: CsvText, options: str) -> CsvReading:
    columns = describe_columns(db, _read_csv(text, options))
    return CsvReading(text, options, columns)


def with_types(
    db: duckdb.DuckDBPyConnection, reading: CsvReading, types: dict[str, str]
) -> CsvReading:
    """The reading with these types, and with the columns its options give."""
    typed = replace(reading, types={**reading.types, **types})
    return replace(typed, columns=describe_columns(db, typed.relation))


def _read_csv(text: CsvText, options: str) -> str:
    return f"read_csv({text.arguments}{options})"
