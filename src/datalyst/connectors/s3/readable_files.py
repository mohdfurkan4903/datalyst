from collections.abc import Sequence
from pathlib import PurePosixPath

from datalyst.connectors.files.file_types import (
    CSV_SUFFIXES,
    EXCEL_SUFFIXES,
    supported_suffixes,
)
from datalyst.connectors.s3.bucket import RemoteFile
from datalyst.core.exceptions import ConfigurationError

MOST_FILES = 5000
PDF_SUFFIX = ".pdf"
GZIP_SUFFIX = ".gz"
HIDDEN_NAME_STARTS = (".", "_", "~$")


def readable(files: Sequence[RemoteFile]) -> list[RemoteFile]:
    """The files that can become tables. Those of programs, such as _SUCCESS and
    .crc files, are left out."""
    suffixes = supported_suffixes() | {PDF_SUFFIX}
    found = [
        file
        for file in files
        if not _is_hidden(file.key) and _has_readable_type(file.key, suffixes)
    ]
    if len(found) > MOST_FILES:
        raise ConfigurationError(
            f"There are {len(found):,} files here, and a source can have "
            f"{MOST_FILES:,}. Choose a folder in the bucket."
        )
    return found


def is_pdf(key: str) -> bool:
    return key.lower().endswith(PDF_SUFFIX)


def is_csv(key: str) -> bool:
    name = key.lower().removesuffix(GZIP_SUFFIX)
    return PurePosixPath(name).suffix in CSV_SUFFIXES


def is_workbook(key: str) -> bool:
    return PurePosixPath(key).suffix.lower() in EXCEL_SUFFIXES


def is_gzip(key: str) -> bool:
    return key.lower().endswith(GZIP_SUFFIX)


def _is_hidden(key: str) -> bool:
    """A folder such as "_year=2026" is not: it says something about its files."""
    return any(
        part.startswith(HIDDEN_NAME_STARTS) and "=" not in part
        for part in PurePosixPath(key).parts
    )


def _has_readable_type(key: str, suffixes: set[str]) -> bool:
    name = PurePosixPath(key).name.lower()
    unpacked_name = name.removesuffix(GZIP_SUFFIX)
    return (
        PurePosixPath(name).suffix in suffixes
        or PurePosixPath(unpacked_name).suffix in CSV_SUFFIXES
    )
