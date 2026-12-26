"""Merged cells: the file has their value only in the first cell."""

import re
from collections import defaultdict
from collections.abc import Iterable, Iterator
from typing import Any, NamedTuple

from openpyxl.utils import range_boundaries

# The number of a row, from 1, and its values.
Row = tuple[int, list[Any]]

_MERGED = re.compile(rb'<(?:\w+:)?mergeCell\s[^>]*?ref="([A-Z]+\d+:[A-Z]+\d+)"')
_CHUNK_BYTES = 1024 * 1024
_LONGEST_TAG = 200


class _Tall(NamedTuple):
    """Cells merged over several rows."""

    column: int  # from 0, as all columns here
    last_row: int


class MergedCells:
    def __init__(self, ranges: Iterable[str]) -> None:
        self._tall: dict[int, list[_Tall]] = defaultdict(list)
        self._wide: dict[int, list[range]] = defaultdict(list)
        for merged in ranges:
            left, top, right, bottom = range_boundaries(merged)
            if bottom > top:
                self._tall[top].append(_Tall(left - 1, bottom))
            if right > left:
                self._wide[top].append(range(left - 1, right))

    @classmethod
    def of(cls, worksheet: Any) -> "MergedCells":
        """The reader for large sheets leaves them out, so they are read here."""
        ranges: dict[str, None] = {}
        with worksheet._get_source() as xml:
            rest = b""
            while chunk := xml.read(_CHUNK_BYTES):
                text = rest + chunk
                ranges |= dict.fromkeys(m.decode() for m in _MERGED.findall(text))
                rest = text[-_LONGEST_TAG:]
        return cls(ranges)

    def wide(self, row_number: int) -> list[range]:
        """The columns of each cell that is merged over several of them."""
        return self._wide.get(row_number, [])

    def fill_down(self, rows: Iterable[Row], filled: set[int]) -> Iterator[Row]:
        """The rows, with the value of a tall cell in each row it covers. The columns
        where a value was put are added to ``filled``."""
        open_cells: dict[int, tuple[Any, int]] = {}
        for number, values in rows:
            for column, (value, last_row) in list(open_cells.items()):
                if number > last_row:
                    del open_cells[column]
                    continue
                values += [None] * (column + 1 - len(values))
                if values[column] is None:
                    values[column] = value
                    filled.add(column)
            for cell in self._tall.get(number, []):
                if cell.column < len(values) and values[cell.column] is not None:
                    open_cells[cell.column] = values[cell.column], cell.last_row
            yield number, values
