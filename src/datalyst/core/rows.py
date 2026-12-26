"""Keeps one answer small enough to read, hold, send and draw: a query can return
millions of rows, or a single value of hundreds of megabytes.

``take_rows`` cuts what a driver hands over. By then a long value is already in
memory, so each connector also keeps long values from being read whole: it lets
the database cut them where that is possible (``Cut``), and otherwise stops
reading at ``MAX_READ_BYTES`` (``AnswerTooLargeError``)."""

import time
from collections.abc import Iterable, Iterator, Sequence
from typing import Any, NamedTuple

from datalyst.core.exceptions import AnswerTooLargeError
from datalyst.core.models import QueryResult

MAX_CELL_CHARS = 100_000
MAX_CELL_BYTES = 4 * MAX_CELL_CHARS  # as many characters, in any encoding
MAX_RESULT_CHARS = 20_000_000
MAX_READ_BYTES = 32_000_000
CUT = "… (cut)"


class Cut(NamedTuple):
    """The start of a value that was too long to read whole."""

    start: Any


class Taken(NamedTuple):
    rows: list[list]
    more: bool = False  # there were more rows
    cut: bool = False  # some values are not whole

    def result(self, columns: list[str], started: float) -> QueryResult:
        """The answer of a query that began at ``started`` (``perf_counter``)."""
        return QueryResult(
            columns=columns,
            rows=self.rows,
            row_count=len(self.rows),
            truncated=self.more or self.cut,
            more_rows=self.more,
            values_cut=self.cut,
            elapsed_ms=round((time.perf_counter() - started) * 1000, 2),
        )


def take_rows(rows: Iterable[Sequence[Any]], limit: int) -> Taken:
    """Up to ``limit`` rows, and whether something was left out. No more is read
    than needed, so ``rows`` can be a cursor."""
    kept: list[list] = []
    held = 0
    cut = False
    try:
        for row in rows:
            if len(kept) == limit:
                return Taken(kept, True, cut)
            short = []
            for value in row:
                value, shortened = _short_cell(value)
                short.append(value)
                held += _size(value)
                cut = cut or shortened
            kept.append(short)
            if held > MAX_RESULT_CHARS:
                return Taken(kept, True, cut)
    except AnswerTooLargeError:
        if not kept:
            raise
        return Taken(kept, True, cut)
    return Taken(kept, False, cut)


def put_back(
    rows: Iterable[Sequence[Any]], long: Sequence[int], width: int
) -> Iterator[list]:
    """Rows of a query that gives, after its ``width`` columns, one more for each of
    the ``long`` ones: the start of the value, when it is too long to give whole."""
    for row in rows:
        values = list(row[:width])
        for index, start in zip(long, row[width:], strict=True):
            if start is not None:
                values[index] = Cut(start)
        yield values


def _short_cell(value: Any) -> tuple[Any, bool]:
    """The value, cut if it is too long, and whether it is."""
    already = isinstance(value, Cut)
    if already:
        value = value.start
    if isinstance(value, str) and (already or len(value) > MAX_CELL_CHARS):
        return value[:MAX_CELL_CHARS] + CUT, True
    if isinstance(value, bytes | bytearray | memoryview):
        return bytes(value[:MAX_CELL_CHARS]), already or len(value) > MAX_CELL_CHARS
    if isinstance(value, list | tuple | dict) and _size(value) > MAX_CELL_CHARS:
        return str(value)[:MAX_CELL_CHARS] + CUT, True
    return value, already


def _size(value: Any) -> int:
    """Roughly how many characters a value takes."""
    if isinstance(value, str | bytes):
        return len(value)
    if isinstance(value, dict):
        return sum(_size(k) + _size(v) for k, v in value.items())
    if isinstance(value, list | tuple | set | frozenset):
        return sum(_size(v) for v in value)
    return 8
