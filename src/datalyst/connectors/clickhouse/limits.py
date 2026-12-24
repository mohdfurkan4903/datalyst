"""Stops reading an answer that is too large, or that is no longer needed.

ClickHouse sends blocks of up to 65,000 rows, and the driver reads each whole. When
an answer is closed early the driver still reads the rest of it, to use the
connection again. Both end here, where the driver asks for the next piece.
"""

import threading
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from typing import Any

import urllib3

from datalyst.core.exceptions import AnswerTooLargeError

_reading = threading.local()


class Answer:
    def __init__(self, max_bytes: int | None) -> None:
        self._max_bytes = max_bytes
        self._bytes_read = 0
        self._finished = False
        self.too_large = False

    def finish(self) -> None:
        self._finished = True

    def pieces(self, received: Iterable[bytes]) -> Iterator[bytes]:
        for piece in received:
            self._bytes_read += len(piece)
            if self._max_bytes is not None and self._bytes_read > self._max_bytes:
                self.too_large = True
            if self.too_large or self._finished:
                return
            yield piece

    def checked(self, rows: Iterable[Any]) -> Iterator[Any]:
        """The rows, then an error if they ended because there was too much."""
        try:
            yield from rows
        except Exception:  # an unfinished block; each kind of value fails its own way
            if not self.too_large:
                raise
        if self.too_large:
            raise AnswerTooLargeError


@contextmanager
def one_answer(max_bytes: int | None) -> Iterator[Answer]:
    """The answer of the query that this thread sends next."""
    answer = _reading.answer = Answer(max_bytes)
    try:
        yield answer
    except Exception as e:  # already the first block was too large
        if answer.too_large and not isinstance(e, AnswerTooLargeError):
            raise AnswerTooLargeError from e
        raise
    finally:
        answer.finish()
        _reading.answer = None


class LimitedPoolManager(urllib3.PoolManager):
    def request(self, *args: Any, **kwargs: Any) -> Any:
        response = super().request(*args, **kwargs)
        answer = getattr(_reading, "answer", None)
        if answer is not None and response.status == 200:
            read_pieces = response.stream
            response.stream = lambda *args, **kwargs: answer.pieces(
                read_pieces(*args, **kwargs)
            )
        return response
