"""What a source remembers of its bucket between two refreshes, kept as JSON."""

from typing import NotRequired, TypedDict

from datalyst.connectors.files.writing import ToldWriting, Writing


class PartState(TypedDict):
    """One table read from a file, kept as Parquet."""

    path: str  # below the folder with the parts
    name: str  # of the file, or in a workbook of the sheet or the number of the table
    sheet: bool
    columns: list[str]
    fixed: bool  # a person chose the name
    writing: NotRequired[Writing | None]  # not there if read before it was kept
    told: NotRequired[ToldWriting]
    reading: NotRequired[int]  # EXCEL_READING at the time


class FileState(TypedDict):
    version: str | None  # last read; None to try again next time
    size: int
    checked: str | None  # the version of a PDF whose tables a person approved
    parts: list[PartState]
    problem: NotRequired[str]


class TableState(TypedDict):
    id: str  # of the group of files
    of: str  # changes when the table has to be made again
    files: list[str]
    note: NotRequired[str]


class BucketState(TypedDict):
    place: str
    files: dict[str, FileState]  # by key
    tables: dict[str, TableState]  # by name
    fetched_at: NotRequired[str]
