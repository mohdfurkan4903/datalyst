import os
import shutil
import tempfile
import uuid
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Self

from datalyst.connectors.files.folders import NOT_A_FILES_SOURCE, folder_path
from datalyst.connectors.files.imported_table import ImportedTable
from datalyst.connectors.files.table_files import TABLE_FILE_SUFFIX
from datalyst.connectors.files.worker import read_file
from datalyst.core.exceptions import ConfigurationError, NotFoundError

SCHEME = "files"


@dataclass(frozen=True)
class StoredFile:
    table: str
    size_bytes: int
    updated_at: datetime


class FileStore:
    """The folder holding one uploaded-files data source."""

    scheme = SCHEME

    def __init__(self, root: Path, folder: str) -> None:
        self.folder = folder
        self.directory = folder_path(root, folder)

    @classmethod
    def create(cls, root: Path) -> Self:
        store = cls(root, uuid.uuid4().hex)
        store.directory.mkdir(parents=True, exist_ok=False)
        return store

    @classmethod
    def from_url(cls, root: Path, url: str) -> Self:
        prefix = f"{cls.scheme}://"
        if not url.startswith(prefix):
            raise ConfigurationError(NOT_A_FILES_SOURCE)
        return cls(root, url.removeprefix(prefix).strip("/"))

    @property
    def url(self) -> str:
        return f"{self.scheme}://{self.folder}"

    def add(self, upload: Path, filename: str) -> list[ImportedTable]:
        return read_file(upload, filename, self.directory)

    def add_beside(
        self, upload: Path, filename: str, sent: set[str]
    ) -> list[ImportedTable]:
        """As ``add``, for one of several files sent together. ``sent`` has the tables
        of those before, which it doesn't replace, and gets the ones of this."""
        with tempfile.TemporaryDirectory(prefix=".new-", dir=self.directory) as made:
            return [
                self._put_beside(table, Path(made), filename, sent)
                for table in read_file(upload, filename, Path(made))
            ]

    def _put_beside(
        self, table: ImportedTable, made: Path, filename: str, sent: set[str]
    ) -> ImportedTable:
        name, notes = self._name_beside(table.name, sent), table.notes
        if name != table.name:
            renamed = (
                f"Several files have a table '{table.name}'. The one from "
                f"'{filename}' is '{name}'."
            )
            notes = [renamed, *notes]
        path = self._table_file(name)
        replaced = path.exists()
        os.replace(made / f"{table.name}{TABLE_FILE_SUFFIX}", path)
        sent.add(name)
        return replace(table, name=name, replaced=replaced, notes=notes)

    def _name_beside(self, name: str, sent: set[str]) -> str:
        """Its own name, also when an earlier upload has it: that one is replaced."""
        if name not in sent:
            return name
        number = 2
        while (free := f"{name}_{number}") in sent or self._table_file(free).exists():
            number += 1
        return free

    def _table_file(self, table: str) -> Path:
        return self.directory / f"{table}{TABLE_FILE_SUFFIX}"

    def files(self) -> list[StoredFile]:
        return [
            StoredFile(
                table=path.stem,
                size_bytes=path.stat().st_size,
                updated_at=datetime.fromtimestamp(path.stat().st_mtime, UTC),
            )
            for path in sorted(self.directory.glob(f"*{TABLE_FILE_SUFFIX}"))
        ]

    def remove(self, table: str) -> None:
        path = self._table_file(table)
        if path.parent != self.directory or not path.is_file():
            raise NotFoundError(f"There is no table '{table}' in this source.")
        path.unlink()

    def destroy(self) -> None:
        shutil.rmtree(self.directory, ignore_errors=True)
