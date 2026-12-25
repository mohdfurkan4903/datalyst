"""Makes the table of a group of files."""

import shutil
from collections.abc import Sequence
from datetime import date
from pathlib import Path

from datalyst.connectors.files.names import column_names
from datalyst.connectors.files.table_files import TABLE_FILE_SUFFIX
from datalyst.connectors.s3.join import Join, join_files
from datalyst.connectors.s3.parts_folder import PartsFolder
from datalyst.connectors.s3.tables import Group, partitions

FILE_COLUMN = "source_file"
MOST_BIGINT_DIGITS = 17  # any number of so many digits fits
ISO_DATE_LENGTH = 10


def make_table(group: Group, parts_folder: PartsFolder, directory: Path) -> None:
    """Writes the table's Parquet file to ``directory``."""
    paths = [parts_folder.path_of(part.path) for part in group.parts]
    if len(paths) == 1 and not group.partitions:
        shutil.copyfile(paths[0], directory / f"{group.name}{TABLE_FILE_SUFFIX}")
        return
    columns = list(group.parts[0].columns)
    titles, values = _added_columns(group)
    # The new names must not be those of the file's own columns.
    added = column_names([*columns, *titles])[len(columns) :]
    join = Join(
        name=group.name,
        files=[str(path.resolve()) for path in paths],
        values=values,
        types=[_sql_type(column) for column in zip(*values, strict=True)],
        columns=columns,
        added=added,
        about=_describe_series(len(paths), file_column=added[-1]),
    )
    join_files(join, parts_folder.directory, directory)


def _added_columns(group: Group) -> tuple[list[str], list[list[str]]]:
    """What the folders say about the rows, and which file each is from: files
    may overlap, and only this tells the rows apart. The titles of the columns, and
    their values for each file."""
    titles = list(group.partitions)
    values = []
    for part in group.parts:
        folder_values = partitions(part.key)
        values.append([folder_values[title] for title in titles])
    if len(group.parts) == 1:
        return titles, values
    values = [[*row, part.key] for part, row in zip(group.parts, values, strict=True)]
    return [*titles, FILE_COLUMN], values


def _describe_series(file_count: int, *, file_column: str) -> str:
    if file_count == 1:
        return ""
    return (
        f"Made from {file_count} files of the same kind. If each file "
        f"holds everything up to its date, use only the newest {file_column}."
    )


def _sql_type(values: Sequence[str]) -> str:
    """The type of a value in a folder's name, such as year=2026."""
    if all(_is_whole_number(value) for value in values):
        return "BIGINT"
    if all(_is_date(value) for value in values):
        return "DATE"
    return "VARCHAR"


def _is_whole_number(value: str) -> bool:
    """Not with zeros in front, which a number would lose."""
    return (
        value.isdecimal()
        and len(value) <= MOST_BIGINT_DIGITS
        and value == str(int(value))
    )


def _is_date(value: str) -> bool:
    try:
        date.fromisoformat(value)
    except ValueError:
        return False
    return len(value) == ISO_DATE_LENGTH
