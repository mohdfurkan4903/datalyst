"""Fetches spreadsheets from Google as Excel files, which keep numbers and dates
as such.

A sheet shared with "anyone with the link" is fetched the way a browser does. A
private one is fetched through the Drive API by a service account that the sheet
was shared with. Only addresses made here, at Google, are ever opened."""

import json
import logging
import re
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from email.message import Message
from pathlib import Path
from typing import Any, Self
from urllib.parse import parse_qs, unquote, urljoin, urlsplit

import httpx
import jwt

from datalyst.connectors.connection import GoogleSheet
from datalyst.core.exceptions import ConfigurationError

SCOPE = "https://www.googleapis.com/auth/drive.readonly"
TOKEN_URL = "https://oauth2.googleapis.com/token"
DRIVE_URL = "https://www.googleapis.com/drive/v3/files"
DOCS_URL = "https://docs.google.com/spreadsheets/d"
SHEET_TYPE = "application/vnd.google-apps.spreadsheet"
EXCEL_TYPES = frozenset(
    {
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        "application/vnd.ms-excel.sheet.macroenabled.12",
    }
)
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
TIMEOUT = httpx.Timeout(20.0, read=120.0)
WAITS = (1.0, 3.0)  # seconds before each further try when Google is busy
MOST_REDIRECTS = 5
MOST_ERROR_BYTES = 100_000

_ID = r"[A-Za-z0-9_-]{20,200}"
_SHEET_PATH = re.compile(
    rf"^/(?:a/[^/]+/)?spreadsheets/(?:u/\d+/)?d/(e/)?({_ID})(?:/|$)"
)
_FILE_PATH = re.compile(rf"^/file/(?:u/\d+/)?d/({_ID})(?:/|$)")
SHARE_BY_LINK = (
    "In Google Sheets, choose Share, then under General access "
    '"Anyone with the link" as Viewer. To keep it private, add it as a private '
    "sheet with a service account."
)


def _without_links(record: logging.LogRecord) -> bool:
    """Whoever has the link to a shared sheet can open it, so it is not logged."""
    urls = [a for a in record.args or () if isinstance(a, httpx.URL)]
    return not any(
        _is_google(str(url)) or url.host == "www.googleapis.com" for url in urls
    )


logging.getLogger("httpx").addFilter(_without_links)


@dataclass(frozen=True)
class Fetched:
    title: str
    path: Path


def parse_link(link: str) -> GoogleSheet:
    """The spreadsheet a link from the browser's address bar or the Share window
    leads to."""
    text = link.strip()
    try:
        parts = urlsplit(text if "://" in text else f"https://{text}")
    except ValueError:
        parts = urlsplit("")
    if parts.scheme in ("http", "https"):
        if parts.hostname == "docs.google.com" and (m := _SHEET_PATH.match(parts.path)):
            return GoogleSheet(id=m[2], published=bool(m[1]))
        if parts.hostname == "drive.google.com":
            if m := _FILE_PATH.match(parts.path):
                return GoogleSheet(id=m[1])
            found = parse_qs(parts.query).get("id", [""])[0]
            if parts.path in ("/open", "/uc") and re.fullmatch(_ID, found):
                return GoogleSheet(id=found)
    raise ConfigurationError(
        f"'{text[:80]}' is not a link to a Google Sheet. Copy it from the browser's "
        "address bar: it starts with https://docs.google.com/spreadsheets/d/."
    )


def link_to(sheet: GoogleSheet) -> str:
    if sheet.published:
        return f"{DOCS_URL}/e/{sheet.id}/pubhtml"
    return f"{DOCS_URL}/{sheet.id}/edit"


def service_account(key: str) -> dict[str, str]:
    """What is needed of the JSON file Google makes for a service account."""
    try:
        data = json.loads(key)
        if data["type"] != "service_account":
            raise KeyError("type")
        account = {name: str(data[name]) for name in ("client_email", "private_key")}
        jwt.encode({}, account["private_key"], algorithm="RS256")
    except Exception as e:  # the key is parsed by several libraries
        raise ConfigurationError(
            "This is not the key of a Google service account. In the Google Cloud "
            "console, open the service account, choose Keys, Add key, JSON, and use "
            "the file it downloads."
        ) from e
    return account


def service_account_email(key: str) -> str:
    return service_account(key)["client_email"]


class GoogleClient:
    """Fetches spreadsheets, signing in once if there is a ``key``."""

    def __init__(self, key: str | None = None, most_bytes: int = 200 * 1024**2) -> None:
        self._account = service_account(key) if key else None
        self._most_bytes = most_bytes
        self._token: str | None = None
        self._http = httpx.Client(timeout=TIMEOUT, follow_redirects=False)

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: object) -> None:
        self._http.close()

    def fetch(self, sheet: GoogleSheet, target: Path) -> Fetched:
        """Saves the spreadsheet as an Excel file at ``target``."""
        try:
            if self._account and not sheet.published:
                title = self._private(sheet, target)
            else:
                title = self._shared(sheet, target)
        except httpx.TimeoutException as e:
            raise ConfigurationError(
                "Google took too long to answer. Try again in a moment."
            ) from e
        except httpx.HTTPError as e:
            raise ConfigurationError(
                "Google can't be reached from this server. Check its internet access."
            ) from e
        with target.open("rb") as file:
            if file.read(2) != b"PK":
                raise ConfigurationError("Google sent something that is not a sheet.")
        return Fetched(title or "sheet", target)

    # --- Shared with anyone who has the link --------------------------------------

    def _shared(self, sheet: GoogleSheet, target: Path) -> str:
        if sheet.published:
            url, params = f"{DOCS_URL}/e/{sheet.id}/pub", {"output": "xlsx"}
        else:
            url, params = f"{DOCS_URL}/{sheet.id}/export", {"format": "xlsx"}
        with self._get(url, params) as answer:
            kind = answer.headers.get("content-type", "")
            if answer.status_code == 404:
                raise ConfigurationError(
                    "There is no Google Sheet at this link. Check that the link is "
                    "complete and the sheet was not deleted."
                )
            if answer.status_code in (301, 302, 303, 307, 308, 401, 403):
                raise ConfigurationError(
                    f"This Google Sheet is not shared by link. {SHARE_BY_LINK}"
                )
            if answer.status_code >= 400 or "html" in kind:
                raise ConfigurationError(
                    "Google did not hand out this sheet. It may be too large, its "
                    "owner may have turned off downloading, or it is an Excel file "
                    "that is only opened in Google Sheets: then choose File, Save as "
                    "Google Sheets, and use the link of the new sheet."
                )
            self._save(answer, target)
            return _title(answer.headers.get("content-disposition", ""))

    # --- Shared with a service account --------------------------------------------

    def _private(self, sheet: GoogleSheet, target: Path) -> str:
        url = f"{DRIVE_URL}/{sheet.id}"
        fields = "name,mimeType,exportLinks,capabilities/canDownload"
        with self._get(url, {"fields": fields, "supportsAllDrives": "true"}, True) as a:
            self._check(a)
            about = json.loads(_start(a))
        name, kind = str(about.get("name") or ""), str(about.get("mimeType") or "")
        if about.get("capabilities", {}).get("canDownload") is False:
            raise ConfigurationError(
                f"The owner of '{name}' has turned off downloading for viewers. Ask "
                "them to allow it in the sheet's Share settings."
            )
        if kind.lower() in EXCEL_TYPES:
            params = {"alt": "media", "supportsAllDrives": "true"}
            with self._get(url, params, True) as answer:
                self._check(answer)
                self._save(answer, target)
            return Path(name).stem
        if kind != SHEET_TYPE:
            raise ConfigurationError(f"'{name}' is not a spreadsheet.")
        with self._get(f"{url}/export", {"mimeType": XLSX}, True) as answer:
            if answer.status_code != 403:
                self._check(answer)
                self._save(answer, target)
                return name
            reason, _ = _error(answer)
        # The API exports up to 10 MB. The link meant for browsers has no such limit.
        link = str(about.get("exportLinks", {}).get(XLSX) or "")
        if reason != "exportSizeLimitExceeded" or not _is_google(link):
            raise self._refused(403, reason, "")
        with self._get(link, None, True) as answer:
            if answer.status_code != 200 or "html" in answer.headers.get(
                "content-type", ""
            ):
                raise ConfigurationError(
                    f"'{name}' is larger than the 10 MB that Google hands out to a "
                    "service account. Split it, or share it by link."
                )
            self._save(answer, target)
        return name

    def _signed_in(self) -> str:
        if self._token:
            return self._token
        account, now = self._account or {}, int(time.time())
        claims = {
            "iss": account["client_email"],
            "scope": SCOPE,
            "aud": TOKEN_URL,
            "iat": now,
            "exp": now + 3600,
        }
        signed = jwt.encode(claims, account["private_key"], algorithm="RS256")
        answer = self._http.post(
            TOKEN_URL,
            data={
                "grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer",
                "assertion": signed,
            },
        )
        if answer.status_code >= 500:
            raise ConfigurationError("Google is busy. Try again in a moment.")
        if answer.status_code != 200:
            raise ConfigurationError(
                f"Google does not accept the key of {account['client_email']}. It may "
                "have been deleted or turned off, or this server's clock is wrong. "
                "Make a new key and add it here."
            )
        self._token = str(answer.json()["access_token"])
        return self._token

    def _check(self, answer: httpx.Response) -> None:
        if answer.status_code != 200:
            raise self._refused(answer.status_code, *_error(answer))

    def _refused(self, status: int, reason: str, message: str) -> ConfigurationError:
        email = (self._account or {}).get("client_email", "the service account")
        if reason in ("accessNotConfigured", "SERVICE_DISABLED"):
            return ConfigurationError(
                "The Google Drive API is turned off in the project of the service "
                "account. Turn it on in the Google Cloud console (APIs & Services, "
                "Library, Google Drive API), wait a minute, and try again."
            )
        if status == 429 or status >= 500 or "ateLimitExceeded" in reason:
            return ConfigurationError("Google is busy. Try again in a moment.")
        if status in (403, 404):
            return ConfigurationError(
                f"{email} can't open this sheet. In Google Sheets, choose Share, add "
                "that address as Viewer, and try again."
            )
        return ConfigurationError(f"Google refused to hand out this sheet ({status}).")

    # --- HTTP ---------------------------------------------------------------------

    @contextmanager
    def _get(
        self, url: str, params: dict[str, str] | None, signed: bool = False
    ) -> Iterator[httpx.Response]:
        """The answer, after redirects inside Google. One that leads elsewhere, or
        to the sign-in page, is returned as it is."""
        for wait in (*WAITS, None):
            answer = self._follow(url, params, signed)
            if wait is None or (answer.status_code != 429 and answer.status_code < 500):
                break
            answer.close()
            time.sleep(wait)
        try:
            yield answer
        finally:
            answer.close()

    def _follow(
        self, url: str, params: dict[str, str] | None, signed: bool
    ) -> httpx.Response:
        for _ in range(MOST_REDIRECTS + 1):
            # The token is for Google's API and documents only.
            signs = signed and urlsplit(url).hostname in (
                "www.googleapis.com",
                "docs.google.com",
            )
            headers = {"Authorization": f"Bearer {self._signed_in()}"} if signs else {}
            request = self._http.build_request(
                "GET", url, params=params, headers=headers
            )
            answer = self._http.send(request, stream=True)
            onward = urljoin(url, answer.headers.get("location", ""))
            if not answer.is_redirect or not _is_google(onward):
                return answer
            answer.close()
            url, params = onward, None
        raise httpx.TooManyRedirects("Too many redirects")

    def _save(self, answer: httpx.Response, target: Path) -> None:
        size = 0
        with target.open("wb") as out:
            for chunk in answer.iter_bytes():
                size += len(chunk)
                if size > self._most_bytes:
                    raise ConfigurationError(
                        f"This sheet is larger than the {self._most_bytes // 1024**2} "
                        "MB limit."
                    )
                out.write(chunk)


def _is_google(url: str) -> bool:
    """Where Google keeps documents. Its sign-in page is not among them."""
    parts = urlsplit(url)
    host = parts.hostname or ""
    return (
        parts.scheme == "https"
        and parts.port in (None, 443)
        and (host == "docs.google.com" or host.endswith(".googleusercontent.com"))
    )


def _start(answer: httpx.Response) -> bytes:
    data = b""
    for chunk in answer.iter_bytes():
        data += chunk
        if len(data) > MOST_ERROR_BYTES:
            break
    return data


def _error(answer: httpx.Response) -> tuple[str, str]:
    """Google's reason, such as ``notFound``, and its message."""
    try:
        error: Any = json.loads(_start(answer))["error"]
        reasons = [e.get("reason", "") for e in error.get("errors", [])]
        reasons += [d.get("reason", "") for d in error.get("details", [])]
        return next((r for r in reasons if r), ""), str(error.get("message", ""))
    except (ValueError, KeyError, TypeError, AttributeError):
        return "", ""


def _title(disposition: str) -> str:
    """The name of the spreadsheet, from the name of the file."""
    header = Message()
    header["content-disposition"] = disposition
    # The plain name leaves out spaces and other letters; the other has them all.
    if found := re.search(r"filename\*=UTF-8''([^;]+)", disposition, re.IGNORECASE):
        name = unquote(found[1])
    else:
        name = header.get_filename() or ""
    return name.removesuffix(".xlsx").strip()
