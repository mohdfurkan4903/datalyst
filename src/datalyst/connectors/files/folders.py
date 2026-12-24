"""Each source of files has a folder of its own, with a random name."""

import re
from pathlib import Path
from urllib.parse import urlsplit

from datalyst.core.exceptions import ConfigurationError

NOT_A_FILES_SOURCE = "Not an uploaded-files data source."
_FOLDER_NAME = re.compile(r"^[0-9a-f]{32}$")


def folder_path(files_dir: Path, name: str) -> Path:
    if not _FOLDER_NAME.match(name):
        raise ConfigurationError(NOT_A_FILES_SOURCE)
    return (Path(files_dir) / name).resolve()


def folder_of(url: str, files_dir: Path) -> Path:
    address = urlsplit(url)
    return folder_path(files_dir, address.netloc or address.path.strip("/"))
