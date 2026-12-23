import hashlib
import tempfile
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from datalyst.connectors.connection import ConnectionSettings, GoogleSheet
from datalyst.connectors.files.connector import TABLE_FILE_SUFFIX
from datalyst.connectors.files.fetched import FetchedStore
from datalyst.connectors.files.worker import read_file
from datalyst.connectors.sheets.google import GoogleClient, link_to
from datalyst.core.exceptions import ConfigurationError

SCHEME = "google-sheets"


class SheetsStore(FetchedStore):
    """The folder with the tables last fetched from some Google Sheets. Queries read
    the folder, so they are fast and still work while Google can't be reached."""

    scheme = SCHEME
    # By spreadsheet: its title, tables, when it was fetched, and any problem.
    state_file = ".sheets.json"

    def refresh(
        self, connection: ConnectionSettings, most_bytes: int, strict: bool = False
    ) -> list[str]:
        """Fetches every spreadsheet and brings the tables up to date. Returns what
        went wrong, by spreadsheet: its tables then stay as they were. ``strict``
        refuses instead, and changes nothing."""
        sheets = connection.google_sheets
        if sheets is None:
            raise ConfigurationError("This source has no Google Sheets.")
        with (
            self._alone(),
            tempfile.TemporaryDirectory(prefix=".new-", dir=self.directory) as staging,
            GoogleClient(sheets.key, most_bytes) as google,
        ):
            before = self.state()
            after: dict[str, dict[str, Any]] = {}
            problems = []
            for sheet in sheets.sheets:
                old = before.get(sheet.id)
                try:
                    after[sheet.id] = self._fetch(
                        google, sheet, Path(staging), old, after, before
                    )
                except ConfigurationError as e:
                    title = (old or {}).get("title")
                    problems.append(f"{title}: {e}" if title else str(e))
                    if old:
                        after[sheet.id] = {**old, "problem": str(e)}
            if problems and strict:
                raise ConfigurationError(" ".join(problems))
            for path in Path(staging).glob(f"*{TABLE_FILE_SUFFIX}"):
                self._take_over(path)
            keep = {t for known in after.values() for t in known["tables"]}
            for file in self.files():
                if file.table not in keep:
                    self.remove(file.table)
            self._write_state(after)
        return problems

    def about(self, sheets: Sequence[GoogleSheet]) -> list[dict[str, Any]]:
        state = self.state()
        return [
            {
                "link": link_to(sheet),
                "title": None,
                "tables": [],
                "fetched_at": None,
                "problem": None,
                **{k: v for k, v in state.get(sheet.id, {}).items() if k != "digest"},
            }
            for sheet in sheets
        ]

    def _fetch(
        self,
        google: GoogleClient,
        sheet: GoogleSheet,
        staging: Path,
        old: dict[str, Any] | None,
        done: dict[str, dict[str, Any]],
        before: dict[str, dict[str, Any]],
    ) -> dict[str, Any]:
        with tempfile.TemporaryDirectory() as scratch:
            fetched = google.fetch(sheet, Path(scratch) / "sheet.xlsx")
            digest = hashlib.sha256(fetched.path.read_bytes()).hexdigest()
            now = datetime.now(UTC).isoformat()
            unchanged = (
                old and old["digest"] == digest and old["title"] == fetched.title
            )
            if (
                old
                and unchanged
                and all(self._table_file(t).is_file() for t in old["tables"])
            ):
                return {**old, "fetched_at": now, "problem": None}
            # A table of another spreadsheet keeps its name, also if that one
            # could not be fetched this time.
            taken = {
                table
                for id_, known in {**before, **done}.items()
                if id_ != sheet.id
                for table in known["tables"]
            }
            imported = read_file(
                fetched.path, fetched.title, staging, (fetched.title, taken)
            )
            return {
                "title": fetched.title,
                "digest": digest,
                "tables": [t.name for t in imported],
                "fetched_at": now,
                "problem": None,
            }
