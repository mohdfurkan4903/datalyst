import tempfile
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import duckdb

from datalyst.connectors.files.sql_text import literal, quote
from datalyst.connectors.files.table_files import TABLE_FILE_SUFFIX
from datalyst.core.exceptions import QueryExecutionError

MEMORY_LIMIT = "1GB"


class TablesDatabase:
    """DuckDB with a view for each Parquet file in a folder. Questions can read this
    folder and nothing else on the machine."""

    def __init__(self, directory: Path, timeout_seconds: float) -> None:
        self.tables: dict[str, Path] = {}
        self._directory = directory
        self._timeout_seconds = timeout_seconds
        self._lock = threading.Lock()
        self._files_seen: list[tuple[str, int, int]] | None = None
        self._db = duckdb.connect(":memory:")
        spill = literal(Path(tempfile.gettempdir()).resolve())
        for setting in (
            f"memory_limit = '{MEMORY_LIMIT}'",
            f"temp_directory = '{spill}'",
            f"allowed_directories = ['{literal(directory)}']",
            "enable_external_access = false",
            "autoinstall_known_extensions = false",
            "autoload_known_extensions = false",
            "lock_configuration = true",
        ):
            self._db.execute(f"SET {setting}")

    def refresh(self) -> None:
        """Make the tables match the Parquet files now in the folder."""
        found = {
            path.stem: path
            for path in sorted(self._directory.glob(f"*{TABLE_FILE_SUFFIX}"))
        }
        files_seen = [
            (name, path.stat().st_mtime_ns, path.stat().st_size)
            for name, path in found.items()
        ]
        with self._lock:
            if files_seen == self._files_seen:
                return
            try:
                self._replace_views(found)
            except duckdb.Error as e:
                raise QueryExecutionError(
                    f"Could not read the uploaded files: {error_text(e)}"
                ) from e
            self.tables = found
            self._files_seen = files_seen

    @contextmanager
    def cursor(self) -> Iterator[duckdb.DuckDBPyConnection]:
        """For the tables as they are now. Its query is stopped when it takes too long."""
        self.refresh()
        try:
            cursor = self._db.cursor()
        except duckdb.Error as e:
            raise QueryExecutionError(
                "The uploaded files were closed meanwhile, try again."
            ) from e
        timer = threading.Timer(self._timeout_seconds, cursor.interrupt)
        timer.start()
        try:
            yield cursor
        finally:
            timer.cancel()
            cursor.close()

    def read(self, query: str, action: str) -> list[tuple]:
        """``action`` completes the error's "Could not ..."."""
        _, rows = self.read_with_names(query, action)
        return rows

    def read_with_names(self, query: str, action: str) -> tuple[list[str], list[tuple]]:
        """The names of the columns, and the rows."""
        with self.cursor() as cursor:
            try:
                cursor.execute(query)
                names = [column[0] for column in cursor.description or []]
                return names, cursor.fetchall()
            except duckdb.Error as e:
                raise QueryExecutionError(f"Could not {action}: {error_text(e)}") from e

    def close(self) -> None:
        self._db.close()

    def _replace_views(self, found: dict[str, Path]) -> None:
        for name in self.tables.keys() - found.keys():
            self._db.execute(f"DROP VIEW IF EXISTS {quote(name)}")
        for name, path in found.items():
            self._db.execute(
                f"CREATE OR REPLACE VIEW {quote(name)} AS "
                f"SELECT * FROM read_parquet('{literal(path)}')"
            )


def error_text(error: duckdb.Error) -> str:
    text = " ".join(str(error).split())
    return text[:1].upper() + text[1:] if text else "The query failed."
