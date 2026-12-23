import contextlib
import hashlib
import json
import os
import re
import tempfile
from collections.abc import Iterator, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from datalyst.connectors.connection import ConnectionSettings, GoogleSheet
from datalyst.connectors.files.connector import TABLE_FILE_SUFFIX
from datalyst.connectors.files.excel import import_workbook
from datalyst.connectors.files.importer import table_name
from datalyst.connectors.files.store import FileStore
from datalyst.connectors.sheets.google import GoogleClient, link_to
from datalyst.core.exceptions import ConfigurationError

SCHEME = "google-sheets"
STATE_FILE = ".sheets.json"
LOCK_FILE = ".lock"
# What Google calls a new tab, in the languages people use most.
_UNNAMED = re.compile(
    r"(sheet|hoja|feuille|tabellenblatt|tabelle|foglio|página|pagina|blad|arkusz|лист"
    r"|sayfa|trang tính|시트|シート|工作表|शीट|पत्रक|ورقة)\s*\d+",
    re.IGNORECASE,
)


class SheetsStore(FileStore):
    """The folder with the tables last fetched from some Google Sheets. Queries read
    the folder, so they are fast and still work while Google can't be reached."""

    scheme = SCHEME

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

    def state(self) -> dict[str, dict[str, Any]]:
        """By spreadsheet: its title, tables, when it was fetched, and any problem."""
        try:
            return json.loads((self.directory / STATE_FILE).read_text("utf-8"))
        except (OSError, ValueError):
            return {}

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
                and all(self._file(t).is_file() for t in old["tables"])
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
            imported = import_workbook(
                fetched.path,
                fetched.title,
                staging,
                lambda tabs: _names(fetched.title, tabs, taken),
            )
            return {
                "title": fetched.title,
                "digest": digest,
                "tables": [t.name for t in imported],
                "fetched_at": now,
                "problem": None,
            }

    def _take_over(self, new: Path) -> None:
        """Puts the new table in place, unless it is the same as before: then its date
        stays too, and nothing is learned about it again."""
        current = self.directory / new.name
        if current.is_file() and current.read_bytes() == new.read_bytes():
            return
        os.replace(new, current)

    def _file(self, table: str) -> Path:
        return self.directory / f"{table}{TABLE_FILE_SUFFIX}"

    def _write_state(self, state: dict[str, dict[str, Any]]) -> None:
        pending = self.directory / f"{STATE_FILE}.tmp"
        pending.write_text(json.dumps(state), "utf-8")
        os.replace(pending, self.directory / STATE_FILE)

    @contextlib.contextmanager
    def _alone(self) -> Iterator[None]:
        """The API and the worker may refresh at the same moment: one waits."""
        if not self.directory.is_dir():
            raise ConfigurationError("The files of this source are missing here.")
        with (self.directory / LOCK_FILE).open("w") as file:
            with contextlib.suppress(ImportError, OSError):
                import fcntl

                fcntl.flock(file, fcntl.LOCK_EX)
            yield


def _names(title: str, tabs: list[str], taken: set[str]) -> list[str]:
    """Names that stay the same when tabs are added or removed: the tab's, or the
    spreadsheet's for a tab that was never given one."""
    names: list[str] = []
    for tab in tabs:
        unnamed = _UNNAMED.fullmatch(tab.strip())
        first = unnamed and re.sub(r"\D", "", tab) == "1"
        choices = [title] if first else [f"{title} {tab}"] if unnamed else [tab]
        choices += [f"{title} {tab}", *(f"{title} {tab} {n}" for n in range(2, 1000))]
        # The suffix keeps a dot in a name from looking like one.
        found = (table_name(f"{choice}.xlsx") for choice in choices)
        names.append(next(n for n in found if n not in taken and n not in names))
    return names
