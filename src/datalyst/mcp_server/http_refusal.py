import json

from starlette.types import Send


class Refused(Exception):
    """A request that never reaches the tools."""

    def __init__(self, status: int, message: str, token_sent: bool = False) -> None:
        super().__init__(message)
        self.status = status
        self.message = message
        self.token_sent = token_sent


async def send_refusal(send: Send, refused: Refused, challenge: str | None) -> None:
    kind = "Unauthorized" if refused.status == 401 else "Error"
    body = json.dumps({"error": {"type": kind, "message": refused.message}}).encode()
    headers = [
        (b"content-type", b"application/json"),
        (b"content-length", str(len(body)).encode()),
    ]
    if challenge:
        headers.append((b"www-authenticate", challenge.encode("latin-1")))
    await send(
        {"type": "http.response.start", "status": refused.status, "headers": headers}
    )
    await send({"type": "http.response.body", "body": body})
