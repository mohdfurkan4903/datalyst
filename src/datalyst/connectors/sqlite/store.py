import os
import shutil
from datetime import UTC, datetime
from pathlib import Path

from datalyst.connectors.files.store import FileStore
from datalyst.connectors.sqlite.connection import connect
from datalyst.connectors.sqlite.introspection import read_relations
from datalyst.core.exceptions import ConfigurationError, QueryExecutionError

UPLOAD_KIND = "sqlite-upload"
SQLITE_SUFFIXES = frozenset({".sqlite", ".sqlite3", ".db", ".db3"})
DATABASE_FILE = "database.sqlite"
CHECK_SECONDS = 60


class SQLiteStore(FileStore):
    """The folder of one uploaded SQLite database, kept as it was uploaded so
    its keys and views still work. The address is ``sqlite-upload://<folder>``."""

    scheme = UPLOAD_KIND

    @property
    def path(self) -> Path:
        return self.directory / DATABASE_FILE

    @property
    def size_bytes(self) -> int:
        return self.path.stat().st_size

    @property
    def updated_at(self) -> datetime:
        return datetime.fromtimestamp(self.path.stat().st_mtime, UTC)

    def save(self, upload: Path, filename: str) -> int:
        """Check an uploaded database and put it in place of any earlier one in
        one step, so running questions finish on the old one. Returns the number
        of tables."""
        try:
            with connect(
                upload, seconds=CHECK_SECONDS, unchanging=True, trusted=True
            ) as conn:
                state = conn.execute("PRAGMA quick_check(1)").fetchone()[0]
                tables = len(read_relations(conn)) if state == "ok" else 0
        except QueryExecutionError as e:
            message = str(e).replace(f"'{upload.name}'", f"'{filename}'")
            raise ConfigurationError(f"Could not read '{filename}': {message}") from e
        if state != "ok":
            raise ConfigurationError(f"'{filename}' is damaged: {state}")
        if not tables:
            raise ConfigurationError(
                f"'{filename}' has no tables. If the program that made it was still "
                "open, close it and upload the file again."
            )
        pending = self.directory / f".{DATABASE_FILE}.tmp"
        try:
            shutil.copyfile(upload, pending)
            os.replace(pending, self.path)
        finally:
            pending.unlink(missing_ok=True)
        return tables
