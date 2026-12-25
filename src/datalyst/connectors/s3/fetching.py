import gzip
import tempfile
from pathlib import Path, PurePosixPath

from datalyst.connectors.s3.bucket import BucketClient, RemoteFile
from datalyst.connectors.s3.parts_folder import PartsFolder
from datalyst.connectors.s3.readable_files import GZIP_SUFFIX, is_gzip, is_pdf
from datalyst.connectors.s3.state import FileState, PartState
from datalyst.core.exceptions import ConfigurationError

CHUNK_BYTES = 1024 * 1024
MOST_UNPACKED_TIMES = 10  # the size limit, for what a gzip file holds


def fetch_and_read(
    client: BucketClient,
    file: RemoteFile,
    known: FileState | None,
    parts_folder: PartsFolder,
    most_bytes: int,
) -> FileState:
    """What the file was read as. If it can't be read now, what was read of it
    before (``known``) stays."""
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
            parts = _read(downloaded, file, parts_folder, most_bytes)
        except ConfigurationError as e:
            # It stays unreadable until it changes, so its version is kept.
            return {**state, "problem": str(e)}
    return {**state, "parts": parts}


def explain_too_large(most_bytes: int) -> str:
    return f"It is larger than the {most_bytes // 1024**2} MB limit."


def _read(
    downloaded: Path, file: RemoteFile, parts_folder: PartsFolder, most_bytes: int
) -> list[PartState]:
    path, name = downloaded, PurePosixPath(file.key).name
    if is_gzip(name):
        path, name = downloaded.with_name("plain"), name[: -len(GZIP_SUFFIX)]
        _unpack(downloaded, path, most_bytes * MOST_UNPACKED_TIMES)
    path = path.rename(path.with_suffix(PurePosixPath(name).suffix.lower()))
    return parts_folder.read(path, name, file.key, file.version)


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
        raise ConfigurationError("It is damaged, or not a gzip file.") from e
