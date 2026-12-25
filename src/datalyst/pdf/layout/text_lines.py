from bisect import bisect_right
from collections.abc import Sequence
from dataclasses import dataclass
from statistics import median

from datalyst.pdf.geometry import middle_of
from datalyst.pdf.layout.patterns import DOT_LEADER
from datalyst.pdf.page_content import Word, is_from_scan

SMALLEST_CELL_GAP = 4.0
# The space between two values, as a share of the height of the line.
GAP_BETWEEN_WORDS = 0.9
GAP_WITHIN_SCANNED_TEXT = 1.3
GAP_WITHOUT_SPACE = 0.25


@dataclass
class TextCell:
    """Words close enough to each other to be one value."""

    words: list[Word]

    @property
    def x0(self) -> float:
        return self.words[0]["x0"]

    @property
    def x1(self) -> float:
        return max(word["x1"] for word in self.words)

    @property
    def text(self) -> str:
        return " ".join(word["text"] for word in self.words)


@dataclass
class TextLine:
    cells: list[TextCell]
    top: float
    bottom: float

    @property
    def height(self) -> float:
        return self.bottom - self.top

    @property
    def text(self) -> str:
        return " ".join(cell.text for cell in self.cells)

    @property
    def words(self) -> list[Word]:
        return [word for cell in self.cells for word in cell.words]


def group_into_lines(words: Sequence[Word]) -> list[TextLine]:
    lines = [_text_line(row) for row in _rows_of_words(words)]
    return [line for line in lines if line.cells]


def _rows_of_words(words: Sequence[Word]) -> list[list[Word]]:
    ordered = sorted(words, key=_middle_y)
    middles = [_middle_y(word) for word in ordered]
    rows: list[list[Word]] = []
    for word in ordered:
        if rows and _belongs_to_row(word, rows[-1], middles):
            rows[-1].append(word)
        else:
            rows.append([word])
    return rows


def _belongs_to_row(word: Word, row: Sequence[Word], middles: Sequence[float]) -> bool:
    """``middles`` are the heights of the middle of all words, from top to bottom."""
    top = median(other["top"] for other in row)
    bottom = median(other["bottom"] for other in row)
    height = bottom - top
    if top + 0.2 * height <= _middle_y(word) <= bottom - 0.2 * height:
        return True
    if not is_from_scan(word):
        return False
    # On a scan, the words of a row can be a little higher or lower than the others.
    shared = min(word["bottom"], bottom) - max(word["top"], top)
    is_free = not any(
        other["x0"] < word["x1"] and word["x0"] < other["x1"] for other in row
    )
    return (
        is_free
        and shared >= 0.5 * min(word["bottom"] - word["top"], height)
        and not _is_near_next_row(word, top, bottom, middles)
    )


def _is_near_next_row(
    word: Word, top: float, bottom: float, middles: Sequence[float]
) -> bool:
    """A word about as near to the next row as to this one can stand beside two lines."""
    middle_of_row = (top + bottom) / 2
    next_row = bisect_right(middles, middle_of_row + 0.8 * (bottom - top))
    if next_row == len(middles):
        return False
    distance = _middle_y(word) - middle_of_row
    distance_to_next_row = middles[next_row] - _middle_y(word)
    return distance_to_next_row < 1.8 * distance


def _middle_y(word: Word) -> float:
    return middle_of(word)[1]


def _text_line(row: Sequence[Word]) -> TextLine:
    first, *others = sorted(row, key=lambda word: word["x0"])
    height = median(word["bottom"] - word["top"] for word in row)
    cells = [TextCell([first])]
    for word in others:
        if word["x0"] - cells[-1].x1 > _smallest_gap(cells[-1].words[-1], word, height):
            cells.append(TextCell([word]))
        else:
            cells[-1].words.append(word)
    return TextLine(
        _without_dot_leaders(cells),
        top=min(word["top"] for word in row),
        bottom=max(word["bottom"] for word in row),
    )


def _smallest_gap(before: Word, word: Word, height: float) -> float:
    """The space between two words that makes them two values."""
    if word.get("no_space_before"):
        return GAP_WITHOUT_SPACE * height
    text_id = before.get("text_id")
    were_read_together = text_id is not None and text_id == word.get("text_id")
    gap = GAP_WITHIN_SCANNED_TEXT if were_read_together else GAP_BETWEEN_WORDS
    return max(SMALLEST_CELL_GAP, gap * height)


def _without_dot_leaders(cells: Sequence[TextCell]) -> list[TextCell]:
    words_of_cells = [_words_without_dot_leader(cell.words) for cell in cells]
    return [
        TextCell(words)
        for words in words_of_cells
        if any(word["text"] != "." for word in words)
    ]


def _words_without_dot_leader(words: Sequence[Word]) -> list[Word]:
    kept: list[Word] = []
    for word in words:
        text = DOT_LEADER.sub("", word["text"])
        if text.strip(". ") or word["text"] == ".":
            kept.append({**word, "text": text})
    while len(kept) > 1 and kept[-1]["text"] == ".":
        kept.pop()
    return kept
