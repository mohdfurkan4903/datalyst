"""Chooses the names of a file's tables among those that are there already."""

from dataclasses import replace
from pathlib import Path

from datalyst.connectors.files.file_types import CHECKED_SUFFIX
from datalyst.connectors.files.names import numbered_table_name, table_name
from datalyst.connectors.files.parquet import parquet_table_name
from datalyst.connectors.files.table_files import TABLE_FILE_SUFFIX
from datalyst.connectors.files.table_origins import (
    Origin,
    read_origins,
    write_origins,
)


class TableNames:
    """For the tables of one file. ``sent`` has the tables of the files that came
    together with it, and gets the ones of this."""

    def __init__(self, directory: Path, filename: str, sent: set[str]) -> None:
        self._directory = directory
        self._filename = filename
        self._sent = sent
        self._origins = {
            table: origin
            for table, origin in read_origins(directory).items()
            if self._exists(table)
        }

    @property
    def shown_file(self) -> str:
        """The checked tables of report.pdf arrive as report.pdf.json."""
        if self._filename.lower().endswith(CHECKED_SUFFIX):
            return self._filename[: -len(".json")]
        return self._filename

    def choose(self, table: str) -> str:
        """The name of the table that an earlier version of the file made, which is to
        be replaced, or a free one."""
        origin = Origin.of(self._filename, table)
        name = self._earlier_version(origin)
        if name is None or name in self._sent:
            name = self._free_name(table)
            if origin in self._origins.values():
                # Sent twice at once: the next version replaces the first of them.
                origin = replace(origin, table=name)
        self._origins[name] = origin
        self._sent.add(name)
        return name

    def save(self) -> None:
        write_origins(self._directory, self._origins)

    def _earlier_version(self, origin: Origin) -> str | None:
        for table, known in self._origins.items():
            if known == origin:
                return table
        # Added before origins were remembered: only the name of the file can tell.
        is_of_unknown_file = (
            self._exists(origin.table) and origin.table not in self._origins
        )
        is_named_after_file = origin.table in (
            table_name(self._filename),
            parquet_table_name(self._filename),
        )
        return origin.table if is_of_unknown_file and is_named_after_file else None

    def _free_name(self, table: str) -> str:
        """Its own name, or else one with the name of the file, or with a number."""
        name, file_name = table, table_name(self.shown_file)
        if self._is_taken(name) and name != file_name:
            name = table_name(f"{file_name}_{table}")
        free, number = name, 1
        while self._is_taken(free):
            number += 1
            free = numbered_table_name(name, number)
        return free

    def _is_taken(self, table: str) -> bool:
        return table in self._sent or self._exists(table)

    def _exists(self, table: str) -> bool:
        return (self._directory / f"{table}{TABLE_FILE_SUFFIX}").exists()
