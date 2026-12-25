"""Sheets shared with a service account, fetched through Google's Drive API."""

import json
from pathlib import Path
from typing import Any

import httpx

from datalyst.connectors.sheets.answers import (
    GOOGLE_IS_BUSY,
    UNEXPECTED_ANSWER,
    is_web_page,
    means_busy,
    read_start,
    save_answer,
)
from datalyst.connectors.sheets.google_requests import GoogleRequests, is_google
from datalyst.core.connection import GoogleSheet
from datalyst.core.exceptions import ConfigurationError

DRIVE_URL = "https://www.googleapis.com/drive/v3/files"
SHEET_TYPE = "application/vnd.google-apps.spreadsheet"
XLSX_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
EXCEL_TYPES = (XLSX_TYPE, "application/vnd.ms-excel.sheet.macroenabled.12")
ABOUT_FIELDS = "name,mimeType,exportLinks,capabilities/canDownload"
SHARED_DRIVES_TOO = {"supportsAllDrives": "true"}

# Google's words for why it refused.
API_TURNED_OFF_REASONS = ("accessNotConfigured", "SERVICE_DISABLED")
TOO_LARGE_REASON = "exportSizeLimitExceeded"


class PrivateSheets:
    def __init__(
        self, google: GoogleRequests, account_email: str, most_bytes: int
    ) -> None:
        self._google = google
        self._account_email = account_email
        self._most_bytes = most_bytes

    def fetch(self, sheet: GoogleSheet, target: Path) -> str:
        """Saves it as an Excel file. Returns its title."""
        url = f"{DRIVE_URL}/{sheet.id}"
        about = self._read_about(url)
        name = str(about.get("name") or "")
        file_type = str(about.get("mimeType") or "")
        if about.get("capabilities", {}).get("canDownload") is False:
            raise ConfigurationError(
                f"The owner of '{name}' has turned off downloading for viewers. Ask "
                "them to allow it in the sheet's Share settings."
            )
        if file_type.lower() in EXCEL_TYPES:
            self._download(url, target)
            return Path(name).stem
        if file_type != SHEET_TYPE:
            raise ConfigurationError(f"'{name}' is not a spreadsheet.")
        self._export(url, about, name, target)
        return name

    def _read_about(self, url: str) -> dict[str, Any]:
        params = {"fields": ABOUT_FIELDS, **SHARED_DRIVES_TOO}
        with self._google.get(url, params, signed=True) as answer:
            self._check(answer)
            try:
                about = json.loads(read_start(answer))
            except ValueError as e:
                raise ConfigurationError(UNEXPECTED_ANSWER) from e
        if not isinstance(about, dict):
            raise ConfigurationError(UNEXPECTED_ANSWER)
        return about

    def _download(self, url: str, target: Path) -> None:
        params = {"alt": "media", **SHARED_DRIVES_TOO}
        with self._google.get(url, params, signed=True) as answer:
            self._check(answer)
            save_answer(answer, target, self._most_bytes)

    def _export(self, url: str, about: dict[str, Any], name: str, target: Path) -> None:
        params = {"mimeType": XLSX_TYPE}
        with self._google.get(f"{url}/export", params, signed=True) as answer:
            if answer.status_code != 403:
                self._check(answer)
                save_answer(answer, target, self._most_bytes)
                return
            reason = _refusal_reason(answer)
        # The API exports up to 10 MB. The link meant for browsers has no such limit.
        browser_link = str(about.get("exportLinks", {}).get(XLSX_TYPE) or "")
        if reason != TOO_LARGE_REASON or not is_google(browser_link):
            raise self._refusal(403, reason)
        self._download_large(browser_link, name, target)

    def _download_large(self, browser_link: str, name: str, target: Path) -> None:
        with self._google.get(browser_link, signed=True) as answer:
            if answer.status_code != 200 or is_web_page(answer):
                raise ConfigurationError(
                    f"'{name}' is larger than the 10 MB that Google hands out to a "
                    "service account. Split it, or share it by link."
                )
            save_answer(answer, target, self._most_bytes)

    def _check(self, answer: httpx.Response) -> None:
        if answer.status_code != 200:
            raise self._refusal(answer.status_code, _refusal_reason(answer))

    def _refusal(self, status: int, reason: str) -> ConfigurationError:
        if reason in API_TURNED_OFF_REASONS:
            return ConfigurationError(
                "The Google Drive API is turned off in the project of the service "
                "account. Turn it on in the Google Cloud console (APIs & Services, "
                "Library, Google Drive API), wait a minute, and try again."
            )
        # Also "userRateLimitExceeded" and "rateLimitExceeded".
        if means_busy(status) or "ateLimitExceeded" in reason:
            return ConfigurationError(GOOGLE_IS_BUSY)
        if status in (403, 404):
            return ConfigurationError(
                f"{self._account_email} can't open this sheet. In Google Sheets, "
                "choose Share, add that address as Viewer, and try again."
            )
        return ConfigurationError(f"Google refused to hand out this sheet ({status}).")


def _refusal_reason(answer: httpx.Response) -> str:
    """Google's word for it, such as ``notFound``. Empty if it gave none."""
    try:
        error: Any = json.loads(read_start(answer))["error"]
        entries = [*error.get("errors", []), *error.get("details", [])]
        reasons = [entry.get("reason", "") for entry in entries]
    except (ValueError, KeyError, TypeError, AttributeError):
        return ""
    return next((reason for reason in reasons if reason), "")
