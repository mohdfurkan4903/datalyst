import re
from urllib.parse import SplitResult, parse_qs, urlsplit

from datalyst.core.connection import GoogleSheet
from datalyst.core.exceptions import ConfigurationError

DOCS_URL = "https://docs.google.com/spreadsheets/d"

_ID = r"[A-Za-z0-9_-]{20,200}"
_SHEET_PATH = re.compile(
    rf"^/(?:a/[^/]+/)?spreadsheets/(?:u/\d+/)?d/(?P<published>e/)?(?P<id>{_ID})(?:/|$)"
)
_FILE_PATH = re.compile(rf"^/file/(?:u/\d+/)?d/(?P<id>{_ID})(?:/|$)")
_PATHS_WITH_ID_IN_QUERY = ("/open", "/uc")


def parse_link(link: str) -> GoogleSheet:
    """The spreadsheet a link from the browser's address bar or the Share window
    leads to."""
    text = link.strip()
    sheet = _find_sheet(text if "://" in text else f"https://{text}")
    if sheet is None:
        raise ConfigurationError(
            f"'{text[:80]}' is not a link to a Google Sheet. Copy it from the browser's "
            "address bar: it starts with https://docs.google.com/spreadsheets/d/."
        )
    return sheet


def link_to(sheet: GoogleSheet) -> str:
    if sheet.published:
        return f"{DOCS_URL}/e/{sheet.id}/pubhtml"
    return f"{DOCS_URL}/{sheet.id}/edit"


def _find_sheet(url: str) -> GoogleSheet | None:
    try:
        address = urlsplit(url)
    except ValueError:
        return None
    if address.scheme not in ("http", "https"):
        return None
    if address.hostname == "docs.google.com":
        return _find_sheet_in_docs(address)
    if address.hostname == "drive.google.com":
        return _find_sheet_in_drive(address)
    return None


def _find_sheet_in_docs(address: SplitResult) -> GoogleSheet | None:
    found = _SHEET_PATH.match(address.path)
    if not found:
        return None
    return GoogleSheet(id=found["id"], published=bool(found["published"]))


def _find_sheet_in_drive(address: SplitResult) -> GoogleSheet | None:
    if found := _FILE_PATH.match(address.path):
        return GoogleSheet(id=found["id"])
    if address.path not in _PATHS_WITH_ID_IN_QUERY:
        return None
    sheet_id = parse_qs(address.query).get("id", [""])[0]
    return GoogleSheet(id=sheet_id) if re.fullmatch(_ID, sheet_id) else None
