import logging
import time
from collections.abc import Iterator
from contextlib import contextmanager
from urllib.parse import urljoin, urlsplit

import httpx

from datalyst.connectors.sheets.answers import means_busy
from datalyst.connectors.sheets.service_account import SignIn

WAITS = (1.0, 3.0)  # seconds before each further try when Google is busy
MOST_REDIRECTS = 5
# The token is for Google's API and documents only.
HOSTS_THAT_GET_THE_TOKEN = ("www.googleapis.com", "docs.google.com")


def is_google(url: str) -> bool:
    """Where Google keeps documents. Its sign-in page is not among them."""
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        return False
    host = parts.hostname or ""
    return (
        parts.scheme == "https"
        and port in (None, 443)
        and (host == "docs.google.com" or host.endswith(".googleusercontent.com"))
    )


def _names_no_sheet(record: logging.LogRecord) -> bool:
    """Whoever has the link to a shared sheet can open it, so it is not logged."""
    urls = [value for value in record.args or () if isinstance(value, httpx.URL)]
    return not any(
        is_google(str(url)) or url.host == "www.googleapis.com" for url in urls
    )


logging.getLogger("httpx").addFilter(_names_no_sheet)


def _redirect_address(url: str, answer: httpx.Response) -> str | None:
    if not answer.is_redirect:
        return None
    try:
        return urljoin(url, answer.headers["location"])
    except ValueError:  # not an address at all
        return None


class GoogleRequests:
    """Asks Google for something, again when it is busy."""

    def __init__(self, http: httpx.Client, sign_in: SignIn | None) -> None:
        self._http = http
        self._sign_in = sign_in

    @contextmanager
    def get(
        self, url: str, params: dict[str, str] | None = None, *, signed: bool = False
    ) -> Iterator[httpx.Response]:
        """The answer, after redirects inside Google. One that leads elsewhere, or
        to the sign-in page, is returned as it is."""
        answer = self._ask_until_not_busy(url, params, signed)
        try:
            yield answer
        finally:
            answer.close()

    def _ask_until_not_busy(
        self, url: str, params: dict[str, str] | None, signed: bool
    ) -> httpx.Response:
        for seconds in WAITS:
            answer = self._follow_redirects(url, params, signed)
            if not means_busy(answer.status_code):
                return answer
            answer.close()
            time.sleep(seconds)
        return self._follow_redirects(url, params, signed)

    def _follow_redirects(
        self, url: str, params: dict[str, str] | None, signed: bool
    ) -> httpx.Response:
        for _ in range(MOST_REDIRECTS + 1):
            request = self._http.build_request(
                "GET", url, params=params, headers=self._headers(url, signed)
            )
            answer = self._http.send(request, stream=True)
            next_url = _redirect_address(url, answer)
            if next_url is None or not is_google(next_url):
                return answer
            answer.close()
            url, params = next_url, None
        raise httpx.TooManyRedirects("Too many redirects")

    def _headers(self, url: str, signed: bool) -> dict[str, str]:
        if not signed or urlsplit(url).hostname not in HOSTS_THAT_GET_THE_TOKEN:
            return {}
        return {"Authorization": f"Bearer {self._sign_in.token()}"}
