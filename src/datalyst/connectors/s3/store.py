import gzip
import hashlib
import json
import shutil
import tempfile
import time
from collections.abc import Sequence
from datetime import UTC, date, datetime
from pathlib import Path, PurePosixPath
from typing import Any

import duckdb

from datalyst.connectors.connection import S3Bucket
from datalyst.connectors.files.connector import ABOUT_KEY, TABLE_FILE_SUFFIX
from datalyst.connectors.files.fetched import FetchedStore
from datalyst.connectors.files.importer import (
    CHECKED_SUFFIX,
    CSV_SUFFIXES,
    column_names,
    literal,
    publish,
    supported_suffixes,
)
from datalyst.connectors.files.profiling import quote
from datalyst.connectors.files.worker import read_file
from datalyst.connectors.s3.bucket import MOST_FILES, BucketClient, RemoteFile
from datalyst.connectors.s3.tables import Group, Part, group, partitions
from datalyst.core.exceptions import ConfigurationError

SCHEME = "s3"
PARTS = ".parts"
GZIP = ".gz"
# A worker's job has to end in time (WorkerSetup.lease): the rest follows in the next.
MOST_SECONDS = 300
MOST_SHOWN = 5  # problems with single files, in one message
FILE_COLUMN = "source_file"


class S3Store(FetchedStore):
    """The tables made from the files of a bucket. Only files that are new or changed
    are fetched. Each is kept as Parquet, and the tables are made from those."""

    scheme = SCHEME
    # Where the files are from, what each was read as, and what each table is of.
    state_file = ".s3.json"

    def refresh(
        self, bucket: S3Bucket, most_bytes: int, seconds: float = MOST_SECONDS
    ) -> tuple[list[str], bool]:
        """Brings the tables up to date. Returns what went wrong, and whether there
        is more to fetch: the tables stay as they were until all is here, so that no
        total is ever made from half of the files."""
        until = time.monotonic() + seconds
        with self._alone(), BucketClient(bucket) as client:
            place = f"{bucket.endpoint or ''}|{bucket.bucket}|{bucket.folder}"
            state = self.state()
            if state.get("place") != place:
                state = {"place": place, "files": {}, "tables": state.get("tables", {})}
            files: dict[str, dict] = state["files"]
            listed = {file.key: file for file in readable(client.files())}
            for key in files.keys() - listed.keys():
                self._drop(files.pop(key))
            waiting = [f for f in listed.values() if self._is_new(files.get(f.key), f)]
            for done, file in enumerate(waiting):
                if time.monotonic() > until:
                    self._write_state(state)
                    left = len(waiting) - done
                    return [f"Fetching files: {left} of {len(listed)} to go."], True
                files[file.key] = self._fetch(client, file, files, most_bytes)
                if done % 50 == 49:  # so that a restart does not begin again
                    self._write_state(state)
            state["tables"] = self._build(files, state["tables"], bucket.bucket)
            state["fetched_at"] = datetime.now(UTC).isoformat()
            self._write_state(state)
            self._tidy(files)
        return _summed_up(
            [f"{k}: {f['problem']}" for k, f in files.items() if f.get("problem")]
        ), False

    def about(self) -> dict[str, Any]:
        """The tables with their files, and the PDFs a person has yet to check."""
        state = self.state()
        files = state.get("files", {})
        return {
            "fetched_at": state.get("fetched_at"),
            "tables": [
                {"table": name, "files": len(made["files"]), "first": made["files"][0]}
                for name, made in sorted(state.get("tables", {}).items())
            ],
            "pdfs": [
                {
                    "key": key,
                    "version": file["version"],
                    "checked": file["checked"] == file["version"],
                }
                for key, file in sorted(files.items())
                if is_pdf(key)
            ],
            "problems": [
                {"key": key, "problem": file["problem"]}
                for key, file in sorted(files.items())
                if file.get("problem")
            ],
        }

    def pdf(self, bucket: S3Bucket, key: str, target: Path, most_bytes: int) -> None:
        """Fetches a PDF for a person to check, in the version last found."""
        file = self.state().get("files", {}).get(key)
        if file is None or not is_pdf(key):
            raise ConfigurationError("There is no such PDF. Check for changes first.")
        if file["size"] > most_bytes:
            raise ConfigurationError(_too_large(most_bytes))
        with BucketClient(bucket) as client:
            client.fetch(RemoteFile(key, file["version"], file["size"]), target)

    def add_checked(self, key: str, version: str, tables: Path, bucket: str) -> None:
        """The tables of a PDF, as a person approved them."""
        with self._alone():
            state = self.state()
            file = state.get("files", {}).get(key)
            if file is None or not is_pdf(key) or file["version"] != version:
                raise ConfigurationError(
                    "The PDF has changed in the bucket. Check its tables again."
                )
            name = f"{PurePosixPath(key).stem}{CHECKED_SUFFIX}"
            file["parts"] = self._import(tables, name, key, version, fixed=True)
            file["checked"] = version
            state["tables"] = self._build(state["files"], state["tables"], bucket)
            self._write_state(state)

    # --- Files ------------------------------------------------------------------------

    def _is_new(self, known: dict | None, file: RemoteFile) -> bool:
        return (
            known is None
            or known["version"] != file.version
            or not all((self._parts / p["path"]).is_file() for p in known["parts"])
        )

    def _fetch(
        self,
        client: BucketClient,
        file: RemoteFile,
        files: dict[str, dict],
        most_bytes: int,
    ) -> dict[str, Any]:
        """What the file was read as. If it can't be read now, what was read of it
        before stays."""
        old = files.get(file.key) or {"parts": [], "checked": None, "version": None}
        new = {"version": file.version, "size": file.size, "checked": old["checked"]}
        if is_pdf(file.key):
            return {**new, "parts": old["parts"]}
        if file.size > most_bytes:
            return {
                **new,
                "version": None,  # looked at again: the limit may change
                "parts": old["parts"],
                "problem": _too_large(most_bytes),
            }
        name = PurePosixPath(file.key).name
        fetched = False
        try:
            with tempfile.TemporaryDirectory() as scratch:
                path = Path(scratch) / "file"
                client.fetch(file, path)
                fetched = True
                if name.lower().endswith(GZIP):
                    name = name[: -len(GZIP)]
                    path = _unpacked(path, Path(scratch) / "plain", most_bytes)
                path = path.rename(path.with_suffix(PurePosixPath(name).suffix.lower()))
                parts = self._import(path, name, file.key, file.version)
        except ConfigurationError as e:
            # One that could not be fetched is tried again next time. One that can't be
            # read stays so until it changes.
            version = file.version if fetched else None
            return {
                **new,
                "version": version,
                "parts": old["parts"],
                "problem": str(e),
            }
        return {**new, "parts": parts}

    def _import(
        self, path: Path, name: str, key: str, version: str, fixed: bool = False
    ) -> list[dict[str, Any]]:
        self._parts.mkdir(exist_ok=True)
        digest = hashlib.sha256(f"{key}|{version}".encode()).hexdigest()[:32]
        folder = self._parts / digest
        shutil.rmtree(folder, ignore_errors=True)
        try:
            tables = read_file(path, name, folder)
        except BaseException:
            shutil.rmtree(folder, ignore_errors=True)
            raise
        sheets = PurePosixPath(name).suffix.lower() in (".xlsx", ".xlsm")
        return [
            {
                "path": f"{digest}/{table.name}{TABLE_FILE_SUFFIX}",
                "name": table.name,
                "sheet": sheets and len(tables) > 1,
                "columns": table.columns,
                "fixed": fixed,
            }
            for table in tables
        ]

    @property
    def _parts(self) -> Path:
        return self.directory / PARTS

    def _drop(self, file: dict[str, Any]) -> None:
        for part in file["parts"]:
            shutil.rmtree((self._parts / part["path"]).parent, ignore_errors=True)

    def _tidy(self, files: dict[str, dict]) -> None:
        """Removes what was read of earlier versions."""
        used = {p["path"].split("/")[0] for f in files.values() for p in f["parts"]}
        if self._parts.is_dir():
            for folder in self._parts.iterdir():
                if folder.name not in used:
                    shutil.rmtree(folder, ignore_errors=True)

    # --- Tables -----------------------------------------------------------------------

    def _build(
        self, files: dict[str, dict], before: dict[str, dict], bucket: str
    ) -> dict[str, dict]:
        parts = [
            Part(
                key=key,
                version=file["version"],
                **{**p, "columns": tuple(p["columns"])},
            )
            for key, file in files.items()
            for p in file["parts"]
        ]
        made: dict[str, dict] = {}
        with tempfile.TemporaryDirectory(prefix=".new-", dir=self.directory) as staging:
            names = {known["id"]: name for name, known in before.items()}
            for table in group(parts, bucket, names):
                of = hashlib.sha256(
                    json.dumps([[p.key, p.path] for p in table.parts]).encode()
                ).hexdigest()
                known = before.get(table.name)
                current = self._table_file(table.name).is_file()
                if not (known and known["of"] == of and current):
                    self._make(table, Path(staging))
                made[table.name] = {
                    "id": table.id,
                    "of": of,
                    "files": [p.key for p in table.parts],
                }
            for path in Path(staging).glob(f"*{TABLE_FILE_SUFFIX}"):
                self._take_over(path)
        for file in self.files():
            if file.table not in made:
                self.remove(file.table)
        return made

    def _make(self, table: Group, staging: Path) -> None:
        paths = [self._parts / part.path for part in table.parts]
        if len(paths) == 1 and not table.partitions:
            shutil.copyfile(paths[0], staging / f"{table.name}{TABLE_FILE_SUFFIX}")
            return
        columns = list(table.parts[0].columns)
        added, values = self._added_columns(table)
        # The new names must not be those of the file's own columns.
        names = column_names([*columns, *added])[len(columns) :]
        with duckdb.connect(config={"memory_limit": "1GB", "threads": 2}) as db:
            db.execute(f"SET temp_directory = '{literal(staging)}/.spill'")
            db.execute("CREATE TABLE _files (_path VARCHAR, _values VARCHAR[])")
            db.executemany(
                "INSERT INTO _files VALUES (?, ?)",
                [[str(path), row] for path, row in zip(paths, values, strict=True)],
            )
            extra = [
                f"CAST(f._values[{i}] AS {_type([row[i - 1] for row in values])}) "
                f"AS {quote(name)}"
                for i, name in enumerate(names, start=1)
            ]
            listed = ", ".join(f"'{literal(path)}'" for path in paths)
            select = (
                f"SELECT {', '.join(['t.* EXCLUDE (_path)', *extra])} "
                f"FROM read_parquet([{listed}], union_by_name = true, "
                "filename = '_path') t JOIN _files f USING (_path)"
            )
            publish(
                db,
                select,
                table.name,
                [*columns, *names],
                table.name,
                staging,
                about=_about(table, names, _known(db, listed)),
            )

    def _added_columns(self, table: Group) -> tuple[list[str], list[list[str]]]:
        """What the folders say about the rows, and which file each is from: files
        may overlap, and only this tells the rows apart."""
        names, rows = list(table.partitions), []
        for part in table.parts:
            found = partitions(part.key)
            rows.append([found[name] for name in names])
        if len(table.parts) > 1:
            names.append(FILE_COLUMN)
            for part, row in zip(table.parts, rows, strict=True):
                row.append(part.key)
        return names, rows


def is_pdf(key: str) -> bool:
    return key.lower().endswith(".pdf")


def readable(files: Sequence[RemoteFile]) -> list[RemoteFile]:
    """The files that can become tables. Those of programs, such as _SUCCESS and
    .crc files, are left out."""
    suffixes = supported_suffixes() | {".pdf"}
    found = []
    for file in files:
        path = PurePosixPath(file.key)
        name = path.name.lower()
        packed = PurePosixPath(name.removesuffix(GZIP)).suffix in CSV_SUFFIXES
        hidden = any(
            p.startswith((".", "_", "~$")) and "=" not in p for p in path.parts
        )
        if not hidden and (path.suffix.lower() in suffixes or packed):
            found.append(file)
    if len(found) > MOST_FILES:
        raise ConfigurationError(
            f"There are {len(found):,} files here, and a source can have "
            f"{MOST_FILES:,}. Choose a folder in the bucket."
        )
    return found


def _unpacked(path: Path, target: Path, most_bytes: int) -> Path:
    size = 0
    try:
        with gzip.open(path) as packed, target.open("wb") as out:
            while chunk := packed.read(1024 * 1024):
                size += len(chunk)
                if size > most_bytes * 10:
                    raise ConfigurationError("It is too large once unpacked.")
                out.write(chunk)
    except (OSError, EOFError) as e:
        raise ConfigurationError("It is damaged, or not a gzip file.") from e
    return target


def _type(values: list[str]) -> str:
    """The type of a value in a folder's name, such as year=2026."""
    if all(v.isdecimal() and len(v) < 18 and v == str(int(v)) for v in values):
        return "BIGINT"
    try:
        if all(len(v) == 10 and date.fromisoformat(v) for v in values):
            return "DATE"
    except ValueError:
        pass
    return "VARCHAR"


def _known(db: duckdb.DuckDBPyConnection, listed: str) -> dict:
    """What was known about the columns, such as the currency, if it is the same in
    every file."""
    found = db.execute(
        f"SELECT decode(value) FROM parquet_kv_metadata([{listed}]) "
        f"WHERE decode(key) = '{ABOUT_KEY}'"
    ).fetchall()
    every = [json.loads(value).get("columns") or {} for (value,) in found]
    first = every[0] if every else {}
    return {c: v for c, v in first.items() if all(e.get(c) == v for e in every)}


def _about(table: Group, added: list[str], columns: dict) -> dict:
    if len(table.parts) < 2:
        return {"columns": columns}
    return {
        "columns": columns,
        "table": f"Made from {len(table.parts)} files of the same kind. If each file "
        f"holds everything up to its date, use only the newest {added[-1]}.",
    }


def _too_large(most_bytes: int) -> str:
    return f"It is larger than the {most_bytes // 1024**2} MB limit."


def _summed_up(problems: list[str]) -> list[str]:
    more = len(problems) - MOST_SHOWN
    return problems[:MOST_SHOWN] + ([f"And {more} more files."] if more > 0 else [])
