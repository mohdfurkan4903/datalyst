from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import pymysql

from datalyst.core.exceptions import AnswerTooLargeError
from datalyst.core.rows import MAX_READ_BYTES


class RowLimitConnection(pymysql.Connection):
    """Can refuse a row that is too large while it arrives: the server can't be told
    to cut long values, and the driver would first read all of it."""

    _row_limit: int | None = None
    _row_bytes = 0

    @contextmanager
    def refusing_large_rows(self) -> Iterator[None]:
        self._row_limit = MAX_READ_BYTES
        try:
            yield
        finally:
            self._row_limit = None

    # WARNING: these two replace internal methods of PyMySQL. It reads each row as
    # one packet, and each packet in several pieces.
    def _read_packet(self, *args: Any, **kwargs: Any) -> Any:
        self._row_bytes = 0
        return super()._read_packet(*args, **kwargs)

    def _read_bytes(self, num_bytes: int) -> bytes:
        self._row_bytes += num_bytes
        if self._row_limit is not None and self._row_bytes > self._row_limit:
            raise AnswerTooLargeError
        return super()._read_bytes(num_bytes)
