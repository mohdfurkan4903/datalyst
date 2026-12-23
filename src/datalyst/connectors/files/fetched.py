import contextlib
import json
import os
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from datalyst.connectors.files.connector import TABLE_FILE_SUFFIX
from datalyst.connectors.files.store import FileStore
from datalyst.core.exceptions import ConfigurationError

LOCK_FILE = ".lock"


class FetchedStore(FileStore):
    """A folder with tables made from something kept elsewhere, such as Google Sheets
    or a bucket. Queries read the folder, so they are fast and still work while the
    original can't be reached. Next to the tables, a hidden file remembers what they
    were made from."""

    state_file: str

    def state(self) -> dict[str, Any]:
        try:
            return json.loads((self.directory / self.state_file).read_text("utf-8"))
        except (OSError, ValueError):
            return {}

    def _write_state(self, state: dict[str, Any]) -> None:
        pending = self.directory / f"{self.state_file}.tmp"
        pending.write_text(json.dumps(state), "utf-8")
        os.replace(pending, self.directory / self.state_file)

    def _table_file(self, table: str) -> Path:
        return self.directory / f"{table}{TABLE_FILE_SUFFIX}"

    def _take_over(self, new: Path) -> None:
        """Puts the new table in place, unless it is the same as before: then its date
        stays too, and nothing is learned about it again."""
        current = self.directory / new.name
        if current.is_file() and _same(current, new):
            return
        os.replace(new, current)

    @contextlib.contextmanager
    def _alone(self) -> Iterator[None]:
        """The API and the worker may refresh at the same moment: one waits."""
        if not self.directory.is_dir():
            raise ConfigurationError("The files of this source are missing here.")
        with (self.directory / LOCK_FILE).open("w") as file:
            with contextlib.suppress(ImportError, OSError):
                import fcntl

                fcntl.flock(file, fcntl.LOCK_EX)
            yield


def _same(one: Path, other: Path) -> bool:
    if one.stat().st_size != other.stat().st_size:
        return False
    with one.open("rb") as a, other.open("rb") as b:
        while part := a.read(1024 * 1024):
            if part != b.read(1024 * 1024):
                return False
    return True
