"""Sheets shared with anyone who has the link."""

import re
from email.message import Message
from pathlib import Path
from urllib.parse import unquote

import httpx

from datalyst.connectors.sheets.answers import is_web_page, save_answer
from datalyst.connectors.sheets.google_requests import GoogleRequests
from datalyst.connectors.sheets.links import DOCS_URL
from datalyst.core.connection import GoogleSheet
from datalyst.core.exceptions import ConfigurationError

# It asks to sign in, or sends the browser to a page that does.
NOT_SHARED_STATUSES = (301, 302, 303, 307, 308, 401, 403)
NOT_SHARED = (
    "This Google Sheet is not shared by link. "
    "In Google Sheets, choose Share, then under General access "
    '"Anyone with the link" as Viewer. To keep it private, add it as a private '
    "sheet with a service account."
)


def fetch_shared_sheet(
    google: GoogleRequests, sheet: GoogleSheet, target: Path, most_bytes: int
) -> str:
    """Saves it as an Excel file. Returns its title."""
    if sheet.published:
        url, params = f"{DOCS_URL}/e/{sheet.id}/pub", {"output": "xlsx"}
    else:
        url, params = f"{DOCS_URL}/{sheet.id}/export", {"format": "xlsx"}
    with google.get(url, params) as answer:
        _check(answer)
        save_answer(answer, target, most_bytes)
        return _title(answer.headers.get("content-disposition", ""))


def _check(answer: httpx.Response) -> None:
    if answer.status_code == 404:
        raise ConfigurationError(
            "There is no Google Sheet at this link. Check that the link is "
            "complete and the sheet was not deleted."
        )
    if answer.status_code in NOT_SHARED_STATUSES:
        raise ConfigurationError(NOT_SHARED)
    if answer.status_code >= 400 or is_web_page(answer):
        raise ConfigurationError(
            "Google did not hand out this sheet. It may be too large, its "
            "owner may have turned off downloading, or it is an Excel file "
            "that is only opened in Google Sheets: then choose File, Save as "
            "Google Sheets, and use the link of the new sheet."
        )


def _title(content_disposition: str) -> str:
    """The name of the spreadsheet, from the name of the file."""
    # The plain name leaves out spaces and other letters; this one has them all.
    full_name = re.search(
        r"filename\*=UTF-8''([^;]+)", content_disposition, re.IGNORECASE
    )
    header = Message()
    header["content-disposition"] = content_disposition
    name = unquote(full_name[1]) if full_name else header.get_filename() or ""
    return name.removesuffix(".xlsx").strip()
