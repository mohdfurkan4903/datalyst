import contextlib
import os
import shutil
import tempfile
import uuid
from collections.abc import Iterator
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Self

from datalyst.connectors.files.folders import NOT_A_FILES_SOURCE, folder_path
from datalyst.connectors.files.imported_table import ImportedTable
from datalyst.connectors.files.table_files import TABLE_FILE_SUFFIX
from datalyst.connectors.files.table_names import TableNames
from datalyst.connectors.files.worker import read_file
from datalyst.core.exceptions import ConfigurationError, NotFoundError

SCHEME = "files"
LOCK_FILE = ".lock"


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
        """Adds the tables of a file. They replace those of an earlier version of the
        same file, but never a table of another one."""
        return self.add_beside(upload, filename, set())

    def add_beside(
        self, upload: Path, filename: str, sent: set[str]
    ) -> list[ImportedTable]:
        """As ``add``, for one of several files sent together. ``sent`` has the tables
        of those before, which it doesn't replace, and gets the ones of this."""
        with tempfile.TemporaryDirectory(prefix=".new-", dir=self.directory) as made:
            tables = read_file(upload, filename, Path(made))
            with self._alone():
                names = TableNames(self.directory, filename, sent)
                added = [
                    self._put_in_place(table, Path(made), names) for table in tables
                ]
                names.save()
        return added

    def _put_in_place(
        self, table: ImportedTable, made: Path, names: TableNames
    ) -> ImportedTable:
        name = names.choose(table.name)
        path = self._table_file(name)
        replaced, notes = path.exists(), table.notes
        if name != table.name and not replaced:
            renamed = (
                f"Several files have a table '{table.name}'. The one from "
                f"'{names.shown_file}' is '{name}'."
            )
            notes = [renamed, *notes]
        os.replace(made / f"{table.name}{TABLE_FILE_SUFFIX}", path)
        return replace(table, name=name, replaced=replaced, notes=notes)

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

    @contextlib.contextmanager
    def _alone(self) -> Iterator[None]:
        """Two uploads, or a refresh by the API and one by the worker, can come at the
        same moment: one waits."""
        if not self.directory.is_dir():
            raise ConfigurationError("The files of this source are missing here.")
        with (self.directory / LOCK_FILE).open("w") as file:
            with contextlib.suppress(ImportError, OSError):
                import fcntl

                fcntl.flock(file, fcntl.LOCK_EX)
            yield
