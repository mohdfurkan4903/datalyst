import logging
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from fastapi import UploadFile

from datalyst.api.deps import AppServices
from datalyst.connectors.files import FileStore, ImportedTable
from datalyst.connectors.sqlite import SQLiteStore
from datalyst.core.exceptions import ConfigurationError

logger = logging.getLogger(__name__)

CHUNK_BYTES = 1024 * 1024


@contextmanager
def received(app: AppServices, upload: UploadFile) -> Iterator[tuple[Path, str]]:
    """The upload as a temporary file, and the name it was sent with."""
    most_megabytes = app.config.current().files_max_upload_mb
    filename = upload.filename or "upload"
    suffix = Path(filename).suffix.lower()
    with tempfile.TemporaryDirectory() as scratch:
        path = Path(scratch) / f"upload{suffix}"
        if not _copy_up_to(most_megabytes * 1024 * 1024, upload, path):
            raise ConfigurationError(
                f"'{filename}' is larger than the {most_megabytes} MB limit."
            )
        yield path, filename


def _copy_up_to(most_bytes: int, upload: UploadFile, path: Path) -> bool:
    """Returns False, without reading on, when the upload is larger."""
    size = 0
    with path.open("wb") as copy:
        while chunk := upload.file.read(CHUNK_BYTES):
            size += len(chunk)
            if size > most_bytes:
                return False
            copy.write(chunk)
    return True


def import_tables(
    app: AppServices, store: FileStore, upload: UploadFile
) -> list[ImportedTable]:
    with received(app, upload) as (path, filename):
        size = path.stat().st_size
        tables = store.add(path, filename)
    names = ", ".join(table.name for table in tables)
    logger.info("Added the file '%s' (%d bytes) as %s", filename, size, names)
    return tables


def save_database(app: AppServices, store: SQLiteStore, upload: UploadFile) -> int:
    """Returns the number of tables."""
    with received(app, upload) as (path, filename):
        return store.save(path, filename)
