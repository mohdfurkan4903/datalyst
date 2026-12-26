import gzip
import tempfile
from pathlib import Path, PurePosixPath

from datalyst.connectors.files.imported_table import EXCEL_READING
from datalyst.connectors.files.writing import NOTHING_TOLD, ToldWriting
from datalyst.connectors.s3.bucket import BucketClient, RemoteFile
from datalyst.connectors.s3.parts_folder import PartsFolder
from datalyst.connectors.s3.readable_files import (
    GZIP_SUFFIX,
    is_csv,
    is_gzip,
    is_pdf,
    is_workbook,
)
from datalyst.connectors.s3.state import FileState, PartState
from datalyst.core import disk
from datalyst.core.exceptions import ConfigurationError, DiskFullError, NoRowsError

CHUNK_BYTES = 1024 * 1024
MOST_UNPACKED_TIMES = 10  # the size limit, for what a gzip file holds


def is_new(
    file: RemoteFile, known: FileState | None, parts_folder: PartsFolder
) -> bool:
    return (
        known is None
        or known["version"] != file.version
        or not parts_folder.has_all(known["parts"])
        or _was_read_by_older_datalyst(file.key, known)
    )


def _was_read_by_older_datalyst(key: str, known: FileState) -> bool:
    """A CSV file before its dates and numbers were compared with those of its series,
    or a workbook before its sheets were read as they are now."""
    if known.get("problem"):
        return False
    if is_workbook(key):
        return any(part.get("reading") != EXCEL_READING for part in known["parts"])
    return is_csv(key) and any("writing" not in part for part in known["parts"])


def fetch_and_read(
    client: BucketClient,
    file: RemoteFile,
    known: FileState | None,
    parts_folder: PartsFolder,
    most_bytes: int,
    told: ToldWriting = NOTHING_TOLD,
) -> FileState:
    """What the file was read as. If it can't be read now, what was read of it
    before (``known``) stays. ``told`` is what the rest of its series says about how
    dates and numbers are written."""
    state: FileState = {
        "version": file.version,
        "size": file.size,
        "checked": known["checked"] if known else None,
        "parts": known["parts"] if known else [],
    }
    if is_pdf(file.key):  # a person checks its tables first
        return state
    if file.size > most_bytes:
        # Looked at again: the limit may change.
        return {**state, "version": None, "problem": explain_too_large(most_bytes)}
    with tempfile.TemporaryDirectory() as scratch:
        downloaded = Path(scratch) / "file"
        try:
            client.fetch(file, downloaded)
        except ConfigurationError as e:
            return {**state, "version": None, "problem": str(e)}
        try:
            parts = _read(downloaded, file, parts_folder, most_bytes, told)
        except NoRowsError as e:  # its old rows are wrong now
            return {**state, "parts": [], "problem": str(e)}
        except ConfigurationError as e:
            # It stays unreadable until it changes, so its version is kept.
            return {**state, "problem": str(e)}
    return {**state, "parts": parts}


def explain_too_large(most_bytes: int) -> str:
    return f"It is larger than the {most_bytes // 1024**2} MB limit."


def _read(
    downloaded: Path,
    file: RemoteFile,
    parts_folder: PartsFolder,
    most_bytes: int,
    told: ToldWriting,
) -> list[PartState]:
    path, name = downloaded, PurePosixPath(file.key).name
    if is_gzip(name):
        path, name = downloaded.with_name("plain"), name[: -len(GZIP_SUFFIX)]
        _unpack(downloaded, path, most_bytes * MOST_UNPACKED_TIMES)
    path = path.rename(path.with_suffix(PurePosixPath(name).suffix.lower()))
    return parts_folder.read(path, name, file.key, file.version, told=told)


def _unpack(packed_path: Path, target: Path, most_bytes: int) -> None:
    size = 0
    try:
        with gzip.open(packed_path) as packed, target.open("wb") as out:
            while chunk := packed.read(CHUNK_BYTES):
                size += len(chunk)
                if size > most_bytes:
                    raise ConfigurationError("It is too large once unpacked.")
                out.write(chunk)
    except (OSError, EOFError) as e:
        if disk.is_full(e):
            raise DiskFullError from e
        raise ConfigurationError("It is damaged, or not a gzip file.") from e
