from pathlib import Path
from typing import Self

import httpx

from datalyst.connectors.sheets.google_requests import GoogleRequests
from datalyst.connectors.sheets.private_sheets import PrivateSheets
from datalyst.connectors.sheets.service_account import SignIn, read_service_account
from datalyst.connectors.sheets.shared_sheets import fetch_shared_sheet
from datalyst.core.connection import GoogleSheet
from datalyst.core.exceptions import ConfigurationError

TIMEOUT = httpx.Timeout(20.0, read=120.0)
XLSX_START = b"PK"  # of any zip file
NAME_OF_UNTITLED = "sheet"


class GoogleClient:
    """Fetches spreadsheets, signing in once if there is a ``key``."""

    def __init__(self, key: str | None = None, most_bytes: int = 200 * 1024**2) -> None:
        account = read_service_account(key) if key else None
        self._most_bytes = most_bytes
        self._http = httpx.Client(timeout=TIMEOUT, follow_redirects=False)
        sign_in = SignIn(account, self._http) if account else None
        self._requests = GoogleRequests(self._http, sign_in)
        self._private_sheets: PrivateSheets | None = None
        if account:
            self._private_sheets = PrivateSheets(
                self._requests, account.email, most_bytes
            )

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: object) -> None:
        self._http.close()

    def fetch(self, sheet: GoogleSheet, target: Path) -> str:
        """Saves the spreadsheet as an Excel file at ``target``. Returns its title."""
        try:
            title = self._fetch(sheet, target)
        except httpx.TimeoutException as e:
            raise ConfigurationError(
                "Google took too long to answer. Try again in a moment."
            ) from e
        except httpx.HTTPError as e:
            raise ConfigurationError(
                "Google can't be reached from this server. Check its internet access."
            ) from e
        with target.open("rb") as file:
            if file.read(len(XLSX_START)) != XLSX_START:
                raise ConfigurationError("Google sent something that is not a sheet.")
        return title or NAME_OF_UNTITLED

    def _fetch(self, sheet: GoogleSheet, target: Path) -> str:
        # One published to the web is open to all, also when there is a key.
        if self._private_sheets and not sheet.published:
            return self._private_sheets.fetch(sheet, target)
        return fetch_shared_sheet(self._requests, sheet, target, self._most_bytes)
