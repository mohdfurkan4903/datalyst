import hashlib
import tempfile
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, NotRequired, TypedDict

from datalyst.connectors.files.fetched import FetchedStore
from datalyst.connectors.files.imported_table import EXCEL_READING
from datalyst.connectors.files.table_files import TABLE_FILE_SUFFIX
from datalyst.connectors.files.worker import read_file
from datalyst.connectors.sheets.google import GoogleClient
from datalyst.connectors.sheets.links import link_to
from datalyst.core.connection import ConnectionSettings, GoogleSheet
from datalyst.core.exceptions import ConfigurationError, NoRowsError

SCHEME = "google-sheets"


class SheetState(TypedDict):
    """What was last fetched of a spreadsheet."""

    title: str
    digest: str  # of the Excel file
    reading: NotRequired[int]  # EXCEL_READING at the time
    tables: list[str]
    fetched_at: str
    problem: str | None  # why it could not be fetched since then


class SheetsStore(FetchedStore):
    """The folder with the tables last fetched from some Google Sheets. Queries read
    the folder, so they are fast and still work while Google can't be reached."""

    scheme = SCHEME
    # A SheetState for each spreadsheet, by its id.
    state_file = ".sheets.json"

    def refresh(
        self, connection: ConnectionSettings, most_bytes: int, strict: bool = False
    ) -> list[str]:
        """Fetches every spreadsheet and brings the tables up to date. Returns what
        went wrong, by spreadsheet: its tables then stay as they were, unless it is
        empty now. ``strict`` refuses instead, and changes nothing."""
        sheets = connection.google_sheets
        if sheets is None:
            raise ConfigurationError("This source has no Google Sheets.")
        with (
            self._alone(),
            tempfile.TemporaryDirectory(prefix=".new-", dir=self.directory) as staging,
            GoogleClient(sheets.key, most_bytes) as google,
        ):
            state, problems = self._fetch_all(google, sheets.sheets, Path(staging))
            if problems and strict:
                raise ConfigurationError(" ".join(problems))
            self._replace_tables(Path(staging), state)
            self._write_state(state)
        return problems

    def about(self, sheets: Sequence[GoogleSheet]) -> list[dict[str, Any]]:
        state = self.state()
        return [_describe(sheet, state.get(sheet.id, {})) for sheet in sheets]

    def _fetch_all(
        self, google: GoogleClient, sheets: Sequence[GoogleSheet], staging: Path
    ) -> tuple[dict[str, SheetState], list[str]]:
        """Puts new tables in ``staging``. Returns the new state, and what went
        wrong."""
        before: dict[str, SheetState] = self.state()
        after: dict[str, SheetState] = {}
        problems = []
        for sheet in sheets:
            known = before.get(sheet.id)
            # A table of another spreadsheet keeps its name, also if that one
            # could not be fetched this time.
            taken = _tables_of_others(sheet, {**before, **after})
            try:
                after[sheet.id] = self._fetch(google, sheet, known, taken, staging)
            except ConfigurationError as e:
                if known:
                    after[sheet.id] = {**known, "problem": str(e)}
                if known and isinstance(e, NoRowsError):
                    # Its old rows are wrong now. If they come back, they are new.
                    after[sheet.id] |= {"tables": [], "digest": ""}
                title = known.get("title") if known else None
                problems.append(f"{title}: {e}" if title else str(e))
        return after, problems

    def _fetch(
        self,
        google: GoogleClient,
        sheet: GoogleSheet,
        known: SheetState | None,
        taken: set[str],
        staging: Path,
    ) -> SheetState:
        with tempfile.TemporaryDirectory() as scratch:
            path = Path(scratch) / "sheet.xlsx"
            title = google.fetch(sheet, path)
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            fetched_at = datetime.now(UTC).isoformat()
            if known and self._is_unchanged(known, title, digest):
                return {**known, "fetched_at": fetched_at, "problem": None}
            tables = read_file(path, title, staging, (title, taken))
        return {
            "title": title,
            "digest": digest,
            "reading": EXCEL_READING,
            "tables": [table.name for table in tables],
            "fetched_at": fetched_at,
            "problem": None,
        }

    def _is_unchanged(self, known: SheetState, title: str, digest: str) -> bool:
        return (
            known["digest"] == digest
            and known.get("reading") == EXCEL_READING
            and known["title"] == title
            and all(self._table_file(table).is_file() for table in known["tables"])
        )

    def _replace_tables(self, staging: Path, state: Mapping[str, SheetState]) -> None:
        for path in staging.glob(f"*{TABLE_FILE_SUFFIX}"):
            self._take_over(path)
        kept = {table for sheet in state.values() for table in sheet["tables"]}
        for file in self.files():
            if file.table not in kept:
                self.remove(file.table)


def _tables_of_others(sheet: GoogleSheet, state: Mapping[str, SheetState]) -> set[str]:
    return {
        table
        for sheet_id, other in state.items()
        if sheet_id != sheet.id
        for table in other["tables"]
    }


def _describe(sheet: GoogleSheet, known: Mapping[str, Any]) -> dict[str, Any]:
    shown = {
        name: value
        for name, value in known.items()
        if name not in ("digest", "reading")
    }
    return {
        "link": link_to(sheet),
        "title": None,
        "tables": [],
        "fetched_at": None,
        "problem": None,
        **shown,
    }
