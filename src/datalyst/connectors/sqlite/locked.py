from pathlib import Path

from datalyst.connectors.locked import LockedDataSource
from datalyst.connectors.sqlite.connection import is_wal
from datalyst.connectors.sqlite.connector import SQLiteDataSource
from datalyst.connectors.sqlite.validator import SQLiteQueryValidator

MEMORY_BYTES = 4 * 1024**3


class LockedSQLiteDataSource(LockedDataSource):
    """A SQLite file, opened only in locked processes."""

    def __init__(
        self,
        path: Path,
        *,
        unchanging: bool = False,
        timeout_seconds: float = 30,
        max_rows: int = 1000,
    ) -> None:
        self.path = Path(path)
        self._unchanging = unchanging
        super().__init__(
            "sqlite",
            SQLiteDataSource,
            {
                "path": str(self.path.absolute()),
                "unchanging": unchanging,
                "max_rows": max_rows,
            },
            self.path.absolute().parent,
            validator=SQLiteQueryValidator(),
            memory_bytes=MEMORY_BYTES,
            timeout_seconds=timeout_seconds,
        )

    def inspect(self) -> tuple[str, int]:
        state, tables = self._ask("inspect")
        return str(state), int(tables)

    def _writes(self) -> bool:
        # A program that writes in WAL mode shares a helper file with its readers.
        return not self._unchanging and is_wal(self.path)
