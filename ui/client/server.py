from typing import Any
from urllib.parse import quote

import httpx

DEFAULT_TIMEOUT = httpx.Timeout(10.0, read=300.0)
FALLBACK_MESSAGE = "The server could not complete the request. Try again."


class ApiError(Exception):
    def __init__(
        self, status: int, message: str, conversation_id: int | None = None
    ) -> None:
        super().__init__(message)
        self.status = status
        self.message = message
        self.conversation_id = conversation_id  # the chat a failed question is in

    @property
    def unauthorized(self) -> bool:
        return self.status == 401


class Server:
    """Sends requests to Datalyst's API, signed in while it has a ``token``."""

    def __init__(
        self,
        base_url: str,
        transport: httpx.BaseTransport | None,
        token: str | None,
        address: str | None = None,
    ) -> None:
        self.token = token
        self._http = httpx.Client(
            base_url=base_url.rstrip("/"),
            # Whose browser it is: to the API, all requests come from the web app.
            headers={"X-Forwarded-For": address} if address else None,
            timeout=DEFAULT_TIMEOUT,
            # Only for connections that could not be made, so nothing is sent twice:
            # a restart of the server passes unnoticed.
            transport=transport or httpx.HTTPTransport(retries=3),
        )

    def get(self, path: str, **request: Any) -> Any:
        return _read_json(self._send("GET", path, **request))

    def post(self, path: str, **request: Any) -> Any:
        return _read_json(self._send("POST", path, **request))

    def put(self, path: str, **request: Any) -> Any:
        return _read_json(self._send("PUT", path, **request))

    def patch(self, path: str, **request: Any) -> Any:
        return _read_json(self._send("PATCH", path, **request))

    def delete(self, path: str) -> None:
        _read_json(self._send("DELETE", path))

    def get_text(self, path: str, **request: Any) -> str:
        return self._send("GET", path, **request).text

    def get_bytes(self, path: str, **request: Any) -> bytes:
        return self._send("GET", path, **request).content

    def post_for_bytes(self, path: str, **request: Any) -> bytes:
        return self._send("POST", path, **request).content

    def _send(self, method: str, path: str, **request: Any) -> httpx.Response:
        headers = {"Authorization": f"Bearer {self.token}"} if self.token else {}
        try:
            response = self._http.request(method, path, headers=headers, **request)
        except httpx.TimeoutException as e:
            raise ApiError(0, "The server took too long to answer. Try again.") from e
        except httpx.HTTPError as e:
            raise ApiError(
                0, "Cannot reach the Datalyst server. Try again in a moment."
            ) from e
        if response.status_code >= 400:
            raise _error(response)
        return response


def as_path_part(name: str) -> str:
    """A name as one part of an address, whatever characters it has."""
    return quote(name, safe="")


def _read_json(response: httpx.Response) -> Any:
    if response.status_code == 204 or not response.content:
        return None
    try:
        return response.json()
    except ValueError as e:  # a proxy's page, not Datalyst's answer
        raise ApiError(0, FALLBACK_MESSAGE) from e


def _error(response: httpx.Response) -> ApiError:
    """The server's short explanation; never raw bodies such as proxy error pages."""
    try:
        body = response.json()
    except ValueError:
        body = None
    error = body.get("error") if isinstance(body, dict) else None
    if isinstance(error, dict) and isinstance(error.get("message"), str):
        message, chat = error["message"], error.get("conversation_id")
        if response.status_code >= 500 and error.get("reference"):
            message = f"{message} Reference: {error['reference']}"
        return ApiError(response.status_code, message, chat)
    return ApiError(response.status_code, FALLBACK_MESSAGE)
