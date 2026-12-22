"""Keeps one answer small enough to hold, send and draw: a query can return
millions of rows, or a single cell of hundreds of megabytes."""

from collections.abc import Iterable, Sequence
from typing import Any

MAX_CELL_CHARS = 100_000
MAX_RESULT_CHARS = 20_000_000
CUT = "… (cut)"


def take_rows(rows: Iterable[Sequence[Any]], limit: int) -> tuple[list[list], bool]:
    """Up to ``limit`` rows, and whether some were left out. No more is read than
    needed, so ``rows`` can be a cursor."""
    kept: list[list] = []
    held = 0
    for row in rows:
        if len(kept) == limit:
            return kept, True
        short = short_row(row)
        kept.append(short)
        held += row_size(short)
        if held > MAX_RESULT_CHARS:
            return kept, True
    return kept, False


def short_row(row: Iterable[Any]) -> list[Any]:
    return [_short_cell(value) for value in row]


def row_size(row: Iterable[Any]) -> int:
    return sum(_size(value) for value in row)


def _short_cell(value: Any) -> Any:
    if isinstance(value, str) and len(value) > MAX_CELL_CHARS:
        return value[:MAX_CELL_CHARS] + CUT
    if isinstance(value, bytes | bytearray | memoryview):
        return bytes(value[:MAX_CELL_CHARS])
    if isinstance(value, list | tuple | dict) and _size(value) > MAX_CELL_CHARS:
        return str(value)[:MAX_CELL_CHARS] + CUT
    return value


def _size(value: Any) -> int:
    """Roughly how many characters a value takes."""
    if isinstance(value, str | bytes):
        return len(value)
    if isinstance(value, dict):
        return sum(_size(k) + _size(v) for k, v in value.items())
    if isinstance(value, list | tuple | set | frozenset):
        return sum(_size(v) for v in value)
    return 8
