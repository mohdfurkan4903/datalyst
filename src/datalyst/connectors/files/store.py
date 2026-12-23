import os
import shutil
import tempfile
import uuid
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Self

from datalyst.connectors.files.connector import FOLDER, TABLE_FILE_SUFFIX
from datalyst.connectors.files.importer import ImportedTable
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
        if not FOLDER.match(folder):
            raise ConfigurationError("Not an uploaded-files data source.")
        self.folder = folder
        self.directory = (Path(root) / folder).resolve()

    @classmethod
    def create(cls, root: Path) -> Self:
        store = cls(root, uuid.uuid4().hex)
        store.directory.mkdir(parents=True, exist_ok=False)
        return store

    @classmethod
    def from_url(cls, root: Path, url: str) -> Self:
        prefix = f"{cls.scheme}://"
        if not url.startswith(prefix):
            raise ConfigurationError("Not an uploaded-files data source.")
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
            tables = []
            for table in read_file(upload, filename, Path(made)):
                name, notes, number = table.name, table.notes, 1
                while name in sent or (number > 1 and self._path(name).exists()):
                    number += 1
                    name = f"{table.name}_{number}"
                if name != table.name:
                    about = (
                        f"Several files have a table '{table.name}'. The one from "
                        f"'{filename}' is '{name}'."
                    )
                    notes = [about, *notes]
                replaced = self._path(name).exists()
                os.replace(
                    Path(made) / f"{table.name}{TABLE_FILE_SUFFIX}", self._path(name)
                )
                sent.add(name)
                tables.append(replace(table, name=name, replaced=replaced, notes=notes))
        return tables

    def _path(self, table: str) -> Path:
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
        path = self.directory / f"{table}{TABLE_FILE_SUFFIX}"
        if path.parent != self.directory or not path.is_file():
            raise NotFoundError(f"There is no table '{table}' in this source.")
        path.unlink()

    def destroy(self) -> None:
        shutil.rmtree(self.directory, ignore_errors=True)
