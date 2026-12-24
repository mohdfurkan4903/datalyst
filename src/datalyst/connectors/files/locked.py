from pathlib import Path

from datalyst.connectors.files.connector import FilesDataSource
from datalyst.connectors.files.folders import folder_of
from datalyst.connectors.files.validator import FilesQueryValidator
from datalyst.connectors.locked import LockedDataSource

MEMORY_BYTES = 8 * 1024**3


class LockedFilesDataSource(LockedDataSource):
    """The tables of files, opened only in locked processes. The server doesn't read
    them either, though Datalyst made them: what made them had read a file from
    outside."""

    def __init__(
        self,
        url: str,
        files_dir: Path,
        *,
        timeout_seconds: float = 30,
        max_rows: int = 1000,
    ) -> None:
        self.directory = folder_of(url, files_dir)
        super().__init__(
            "files",
            FilesDataSource,
            {
                "url": url,
                "files_dir": str(Path(files_dir).resolve()),
                "max_rows": max_rows,
            },
            self.directory,
            validator=FilesQueryValidator(),
            memory_bytes=MEMORY_BYTES,
            timeout_seconds=timeout_seconds,
        )
