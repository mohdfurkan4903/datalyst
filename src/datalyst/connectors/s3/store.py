import tempfile
import time
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from typing import Any

from datalyst.connectors.files.fetched import FetchedStore
from datalyst.connectors.files.file_types import CHECKED_SUFFIX
from datalyst.connectors.files.table_files import TABLE_FILE_SUFFIX
from datalyst.connectors.files.writing import NOTHING_TOLD, ToldWriting
from datalyst.connectors.s3.bucket import BucketClient, RemoteFile
from datalyst.connectors.s3.fetching import explain_too_large, fetch_and_read, is_new
from datalyst.connectors.s3.joined_tables import make_table
from datalyst.connectors.s3.parts_folder import PartsFolder, all_parts
from datalyst.connectors.s3.readable_files import is_pdf, readable
from datalyst.connectors.s3.series_writing import (
    files_to_read_again,
    note_unclear_dates,
)
from datalyst.connectors.s3.state import BucketState, FileState, TableState
from datalyst.connectors.s3.summary import (
    describe_pdfs,
    describe_problems,
    describe_tables,
    problem_messages,
)
from datalyst.connectors.s3.tables import group
from datalyst.core.connection import S3Bucket
from datalyst.core.exceptions import ConfigurationError

SCHEME = "s3"
PARTS_FOLDER = ".parts"
# A worker's job has to end in time (WorkerSetup.lease): the rest follows in the next.
MOST_SECONDS = 300
FILES_BETWEEN_SAVES = 50  # so that a restart does not begin again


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
        deadline = time.monotonic() + seconds
        with self._alone(), BucketClient(bucket) as client:
            state = self._state_of(bucket)
            files = state["files"]
            listed = {file.key: file for file in readable(client.files())}
            for key in files.keys() - listed.keys():
                self._parts.remove(files.pop(key)["parts"])
            waiting = [
                file
                for file in listed.values()
                if is_new(file, files.get(file.key), self._parts)
            ]
            left = self._fetch(client, waiting, state, most_bytes, deadline)
            if not left:
                told = files_to_read_again(group(all_parts(files), bucket.bucket))
                waiting = [listed[key] for key in told]
                left = self._fetch(client, waiting, state, most_bytes, deadline, told)
            if left:
                return [f"Fetching files: {left} of {len(listed)} to go."], True
            state["tables"] = self._build(files, state["tables"], bucket.bucket)
            state["fetched_at"] = datetime.now(UTC).isoformat()
            self._write_state(state)
            self._parts.remove_all_except(
                part for file in files.values() for part in file["parts"]
            )
        return problem_messages(files), False

    def about(self, bucket: S3Bucket) -> dict[str, Any]:
        """The tables with their files, and the PDFs a person has yet to check. After
        a change to another place, the earlier tables answer questions until the new
        files are here."""
        state = self._state_of(bucket)
        files = state.get("files", {})
        return {
            "fetched_at": state.get("fetched_at"),
            "has_earlier_tables": "fetched_at" not in state
            and bool(state.get("tables")),
            "tables": describe_tables(state.get("tables", {})),
            "pdfs": describe_pdfs(files),
            "problems": describe_problems(files),
        }

    def pdf(self, bucket: S3Bucket, key: str, target: Path, most_bytes: int) -> None:
        """Fetches a PDF for a person to check, in the version last found."""
        file = self.state().get("files", {}).get(key)
        if file is None or not is_pdf(key):
            raise ConfigurationError("There is no such PDF. Check for changes first.")
        if file["size"] > most_bytes:
            raise ConfigurationError(explain_too_large(most_bytes))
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
            file["parts"] = self._parts.read(
                tables, name, key, version, names_fixed=True
            )
            file["checked"] = version
            state["tables"] = self._build(state["files"], state["tables"], bucket)
            self._write_state(state)

    @property
    def _parts(self) -> PartsFolder:
        return PartsFolder(self.directory / PARTS_FOLDER)

    def _state_of(self, bucket: S3Bucket) -> BucketState:
        """What is known of the bucket's files: nothing, if they were from another
        place until now."""
        place = f"{bucket.endpoint or ''}|{bucket.bucket}|{bucket.folder}"
        state = self.state()
        if state.get("place") == place:
            return state
        return {"place": place, "files": {}, "tables": state.get("tables", {})}

    def _fetch(
        self,
        client: BucketClient,
        waiting: Sequence[RemoteFile],
        state: BucketState,
        most_bytes: int,
        deadline: float,
        told: Mapping[str, ToldWriting] | None = None,
    ) -> int:
        """Returns how many files are left for the next time."""
        files = state["files"]
        for done, file in enumerate(waiting):
            if time.monotonic() > deadline:
                self._write_state(state)
                return len(waiting) - done
            files[file.key] = fetch_and_read(
                client,
                file,
                files.get(file.key),
                self._parts,
                most_bytes,
                (told or {}).get(file.key, NOTHING_TOLD),
            )
            if (done + 1) % FILES_BETWEEN_SAVES == 0:
                self._write_state(state)
        return 0

    def _build(
        self,
        files: dict[str, FileState],
        before: dict[str, TableState],
        bucket_name: str,
    ) -> dict[str, TableState]:
        """Makes the tables whose files changed, and removes those without files."""
        names_before = {table["id"]: name for name, table in before.items()}
        built: dict[str, TableState] = {}
        with tempfile.TemporaryDirectory(prefix=".new-", dir=self.directory) as staging:
            for table in group(all_parts(files), bucket_name, names_before):
                digest = table.digest
                if not self._is_current(table.name, digest, before):
                    make_table(table, self._parts, Path(staging))
                built[table.name] = {
                    "id": table.id,
                    "of": digest,
                    "files": [part.key for part in table.parts],
                    "note": note_unclear_dates(table),
                }
            for path in Path(staging).glob(f"*{TABLE_FILE_SUFFIX}"):
                self._take_over(path)
        for file in self.files():
            if file.table not in built:
                self.remove(file.table)
        return built

    def _is_current(
        self, table_name: str, digest: str, before: dict[str, TableState]
    ) -> bool:
        known = before.get(table_name)
        return (
            known is not None
            and known["of"] == digest
            and self._table_file(table_name).is_file()
        )
