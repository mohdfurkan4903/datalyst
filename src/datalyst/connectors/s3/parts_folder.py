import hashlib
import json
import shutil
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path, PurePosixPath

from datalyst.connectors.files.table_files import TABLE_FILE_SUFFIX
from datalyst.connectors.files.worker import read_file
from datalyst.connectors.files.writing import NOTHING_TOLD, ToldWriting
from datalyst.connectors.s3.state import FileState, PartState
from datalyst.connectors.s3.tables import Part

WORKBOOK_SUFFIXES = (".xlsx", ".xlsm")


class PartsFolder:
    """The tables read from each file of a bucket, as Parquet. Each version of a file
    has a folder of its own in it."""

    def __init__(self, directory: Path) -> None:
        self.directory = directory

    def path_of(self, part_path: str) -> Path:
        return self.directory / part_path

    def has_all(self, parts: Sequence[PartState]) -> bool:
        return all(self.path_of(part["path"]).is_file() for part in parts)

    def read(
        self,
        path: Path,
        name: str,
        key: str,
        version: str,
        *,
        names_fixed: bool = False,
        told: ToldWriting = NOTHING_TOLD,
    ) -> list[PartState]:
        """Reads the tables of the file at ``path``, which has this ``key`` and
        ``version`` in the bucket. ``told`` is what the rest of its series says."""
        self.directory.mkdir(exist_ok=True)
        folder_name = hashlib.sha256(
            f"{key}|{version}|{json.dumps(told)}".encode()
        ).hexdigest()[:32]
        folder = self.directory / folder_name
        shutil.rmtree(folder, ignore_errors=True)
        try:
            tables = read_file(path, name, folder, told=told)
        except BaseException:
            shutil.rmtree(folder, ignore_errors=True)
            raise
        is_workbook = PurePosixPath(name).suffix.lower() in WORKBOOK_SUFFIXES
        return [
            {
                "path": f"{folder_name}/{table.name}{TABLE_FILE_SUFFIX}",
                "name": table.name,
                "sheet": is_workbook and len(tables) > 1,
                "columns": table.columns,
                "fixed": names_fixed,
                "writing": table.writing,
                "told": told,
            }
            for table in tables
        ]

    def remove(self, parts: Iterable[PartState]) -> None:
        for part in parts:
            shutil.rmtree(self.path_of(part["path"]).parent, ignore_errors=True)

    def remove_all_except(self, parts: Iterable[PartState]) -> None:
        if not self.directory.is_dir():
            return
        used_folders = {part["path"].split("/")[0] for part in parts}
        for folder in self.directory.iterdir():
            if folder.name not in used_folders:
                shutil.rmtree(folder, ignore_errors=True)


def all_parts(files: Mapping[str, FileState]) -> list[Part]:
    """Those of all files, ready to be grouped into tables."""
    return [
        Part(
            key=key,
            version=file["version"],
            path=part["path"],
            name=part["name"],
            sheet=part["sheet"],
            columns=tuple(part["columns"]),
            fixed=part["fixed"],
            writing=part.get("writing"),
            told=part.get("told", NOTHING_TOLD),
        )
        for key, file in files.items()
        for part in file["parts"]
    ]
