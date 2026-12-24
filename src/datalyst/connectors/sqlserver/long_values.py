"""Long values from SQL Server.

``SET TEXTSIZE`` makes the server cut long text and binary values, but not XML.
python-tds reads a long value in pieces and keeps them all, and it takes a text
that was cut in the middle of a character for a broken connection. ``cut_long_values()``
replaces the one method that reads the pieces: it keeps only the first ones, and
reads past the rest.
"""

from collections.abc import Iterator

from pytds.tds_types import PlpReader

from datalyst.core.rows import MAX_CELL_BYTES

MOST_BYTES = MAX_CELL_BYTES


def cut_long_values() -> None:
    PlpReader.chunks = _chunks


def _chunks(self: PlpReader) -> Iterator[bytes]:
    if self.is_null():
        return
    room = MOST_BYTES
    while left := self._rdr.get_uint():
        while left:
            piece = self._rdr.recv(left)
            left -= len(piece)
            if len(piece) <= room:
                room -= len(piece)
                yield piece
            elif room:
                yield _whole(piece[:room])
                room = 0


def _whole(piece: bytes) -> bytes:
    """Without the first half of a UTF-16 pair at the end: only XML gets here."""
    return piece[:-2] if len(piece) > 1 and piece[-1] & 0xFC == 0xD8 else piece
