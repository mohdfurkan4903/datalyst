"""Reading what Google answered, never more of it than allowed."""

from pathlib import Path

import httpx

from datalyst.core.exceptions import ConfigurationError

GOOGLE_IS_BUSY = "Google is busy. Try again in a moment."
UNEXPECTED_ANSWER = "Google sent an unexpected answer. Try again in a moment."
MOST_START_BYTES = 100_000


def means_busy(status: int) -> bool:
    return status == 429 or status >= 500


def is_web_page(answer: httpx.Response) -> bool:
    """A page for people, where a file was asked for."""
    return "html" in answer.headers.get("content-type", "")


def save_answer(answer: httpx.Response, target: Path, most_bytes: int) -> None:
    size = 0
    with target.open("wb") as out:
        for chunk in answer.iter_bytes():
            size += len(chunk)
            if size > most_bytes:
                raise ConfigurationError(
                    f"This sheet is larger than the {most_bytes // 1024**2} MB limit."
                )
            out.write(chunk)


def read_start(answer: httpx.Response) -> bytes:
    """All of a short answer. The rest of a long one is not worth reading."""
    start = b""
    for chunk in answer.iter_bytes():
        start += chunk
        if len(start) > MOST_START_BYTES:
            break
    return start
