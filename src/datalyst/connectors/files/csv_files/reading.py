from dataclasses import dataclass
from pathlib import Path

import duckdb

from datalyst.connectors.files.source_columns import SourceColumn, describe_columns
from datalyst.connectors.files.sql_text import literal

# Options of DuckDB's read_csv. Each starts with a comma, so they can be joined.
ALL_AS_TEXT = ", all_varchar = true"
# DuckDB guesses separators, quotes and types from the first 20,000 rows or so.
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

    @property
    def relation(self) -> str:
        return _read_csv(self.text, self.layout or self.options)

    @property
    def guess(self) -> str:
        """The table function that says how DuckDB reads the file."""
        return f"sniff_csv({self.text.arguments}{self.options})"


def read_with(db: duckdb.DuckDBPyConnection, text: CsvText, options: str) -> CsvReading:
    columns = describe_columns(db, _read_csv(text, options))
    return CsvReading(text, options, columns)


def _read_csv(text: CsvText, options: str) -> str:
    return f"read_csv({text.arguments}{options})"
