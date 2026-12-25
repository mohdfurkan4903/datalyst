"""Google as Datalyst sees it: shared links, sign-in with a key, and the Drive API."""

import io
import json
import re
from datetime import datetime
from urllib.parse import parse_qs, quote

import httpx
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from openpyxl import Workbook

EMAIL = "reader@project.iam.gserviceaccount.com"
SHEET_TYPE = "application/vnd.google-apps.spreadsheet"
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def sheet_id(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9]", "-", name).ljust(44, "x")


def link(name: str) -> str:
    return f"https://docs.google.com/spreadsheets/d/{sheet_id(name)}/edit?gid=0#gid=0"


def workbook(tabs: dict[str, list[list]], hidden: tuple[str, ...] = ()) -> bytes:
    book = Workbook()
    book.remove(book.active)
    for title, rows in tabs.items():
        tab = book.create_sheet(title)
        for row in rows:
            tab.append(row)
        if title in hidden:
            tab.sheet_state = "hidden"
    # The same content is the same file, as it is from Google.
    book.properties.created = book.properties.modified = datetime(2026, 1, 1)
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


ORDERS = [["Order", "Amount"], ["A-1", 120.5], ["A-2", 80]]


def service_account_key() -> str:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode()
    return json.dumps(
        {
            "type": "service_account",
            "client_email": EMAIL,
            "private_key": pem,
            # A key file someone made up can't send the sign-in elsewhere.
            "token_uri": "https://evil.example/token",
        }
    )


class FakeGoogle:
    def __init__(self) -> None:
        self.files: dict[str, dict] = {}
        self.asked: list[httpx.Request] = []
        self.fail: httpx.Response | Exception | None = None
        self.busy = 0
        self.api_on = True
        self.key_ok = True

    def add(self, name: str, content: bytes, **about) -> str:
        """``shared``: by link; ``for_key``: with the service account."""
        self.files[sheet_id(name)] = {
            "name": name,
            "content": content,
            "shared": True,
            "for_key": True,
            "type": SHEET_TYPE,
            "download": True,
            "big": False,
            **about,
        }
        return link(name)

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.asked.append(request)
        if isinstance(self.fail, Exception):
            raise self.fail
        if self.fail:
            return self.fail
        if self.busy:
            self.busy -= 1
            return httpx.Response(429)
        url = request.url
        if url.host == "oauth2.googleapis.com":
            assert parse_qs(request.content.decode())["assertion"]
            if not self.key_ok:
                return httpx.Response(400, json={"error": "invalid_grant"})
            return httpx.Response(200, json={"access_token": "token-1"})
        if url.host == "docs.google.com":
            return self._docs(request)
        if url.host == "doc-1.googleusercontent.com":
            assert "authorization" not in request.headers
            return self._file(self.files[url.path.strip("/")])
        assert url.host == "www.googleapis.com", url
        return self._drive(request)

    def _docs(self, request: httpx.Request) -> httpx.Response:
        id_ = request.url.path.split("/d/")[1].split("/")[0]
        file = self.files.get(id_)
        signed = request.headers.get("authorization") == "Bearer token-1"
        if id_ == "e":
            file = self.files[request.url.path.split("/")[4]]
            return self._file(file)
        if file is None:
            return httpx.Response(404, html="<html>")
        if not file["shared"] and not (signed and file["for_key"]):
            signin = "https://accounts.google.com/ServiceLogin?continue=x"
            return httpx.Response(302, headers={"location": signin})
        if not file["download"]:
            return httpx.Response(200, html="<html>no")
        to = f"https://doc-1.googleusercontent.com/{id_}"
        return httpx.Response(307, headers={"location": to})

    def _drive(self, request: httpx.Request) -> httpx.Response:
        assert request.headers["authorization"] == "Bearer token-1"
        if not self.api_on:
            return _refused(403, "accessNotConfigured")
        id_ = request.url.path.split("/")[4]
        file = self.files.get(id_)
        if file is None or not file["for_key"]:
            return _refused(404, "notFound")
        if request.url.path.endswith("/export"):
            if file["big"]:
                return _refused(403, "exportSizeLimitExceeded")
            return self._file(file)
        if request.url.params.get("alt") == "media":
            return self._file(file)
        export = f"https://docs.google.com/spreadsheets/d/{id_}/export?format=xlsx"
        return httpx.Response(
            200,
            json={
                "name": file["name"],
                "mimeType": file["type"],
                "exportLinks": {XLSX: export},
                "capabilities": {"canDownload": file["download"]},
            },
        )

    def _file(self, file: dict) -> httpx.Response:
        name = quote(f"{file['name']}.xlsx")
        shown = f"attachment; filename=\"x.xlsx\"; filename*=UTF-8''{name}"
        return httpx.Response(
            200,
            content=file["content"],
            headers={"content-type": XLSX, "content-disposition": shown},
        )


def _refused(status: int, reason: str) -> httpx.Response:
    error = {"message": "No.", "errors": [{"reason": reason}]}
    return httpx.Response(status, json={"error": error})


def install(monkeypatch) -> FakeGoogle:
    from datalyst.connectors.sheets import google, google_requests

    fake, client = FakeGoogle(), httpx.Client

    def make(**kwargs) -> httpx.Client:
        return client(transport=httpx.MockTransport(fake), **kwargs)

    monkeypatch.setattr(google.httpx, "Client", make)
    monkeypatch.setattr(google_requests, "WAITS", (0, 0))
    return fake
