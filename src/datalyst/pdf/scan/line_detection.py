from collections.abc import Iterator, Sequence

import cv2
import numpy as np

from datalyst.pdf.page_content import Word
from datalyst.pdf.scan.page_leveler import PageLeveler
from datalyst.pdf.scan.ruled_line import (
    RuledLine,
    horizontal_line,
    is_horizontal,
    vertical_line,
)

SHORTEST_LINE = 28
VERTICAL_SHARE = 0.6
THICKEST_LINE = 5
WIDEST_BREAK = 3
SOLID_SHARE = 0.85


def detect_ruled_lines(
    image: np.ndarray,
    words: Sequence[Word],
    leveler: PageLeveler,
    pixels_per_point: float,
) -> list[RuledLine]:
    grey = cv2.cvtColor(np.ascontiguousarray(image), cv2.COLOR_RGB2GRAY)
    ink = cv2.adaptiveThreshold(
        leveler.level_image(grey),
        255,
        cv2.ADAPTIVE_THRESH_MEAN_C,
        cv2.THRESH_BINARY_INV,
        25,
        12,
    )
    lines = [
        *_horizontal_lines(ink, pixels_per_point),
        *_vertical_lines(ink, pixels_per_point),
    ]
    return [
        line
        for line in lines
        if not _runs_through_words(line, words)
        and not _is_made_of_letter_sides(line, words)
    ]


def _horizontal_lines(ink: np.ndarray, pixels_per_point: float) -> Iterator[RuledLine]:
    widest_break = int(WIDEST_BREAK * pixels_per_point)
    shortest = int(SHORTEST_LINE * pixels_per_point)
    for x, y, width, height in _long_shapes(
        ink, widest_break=(3, widest_break), smallest_shape=(1, shortest)
    ):
        if height <= THICKEST_LINE * pixels_per_point:
            x0, x1 = float(x) / pixels_per_point, float(x + width) / pixels_per_point
            top = float(y) / pixels_per_point
            bottom = float(y + height) / pixels_per_point
            yield horizontal_line(x0, x1, y=(top + bottom) / 2)


def _vertical_lines(ink: np.ndarray, pixels_per_point: float) -> Iterator[RuledLine]:
    widest_break = int(WIDEST_BREAK * pixels_per_point)
    shortest = int(VERTICAL_SHARE * int(SHORTEST_LINE * pixels_per_point))
    for x, y, width, height in _long_shapes(
        ink, widest_break=(widest_break, 3), smallest_shape=(shortest, 1)
    ):
        if width <= THICKEST_LINE * pixels_per_point:
            x0, x1 = float(x) / pixels_per_point, float(x + width) / pixels_per_point
            top = float(y) / pixels_per_point
            bottom = float(y + height) / pixels_per_point
            around = ink[y : y + height, max(0, x - 1) : x + width + 1]
            line = vertical_line((x0 + x1) / 2, top, bottom)
            yield {**line, "solid_share": float(around.any(axis=1).mean())}


def _long_shapes(
    ink: np.ndarray, widest_break: tuple[int, int], smallest_shape: tuple[int, int]
) -> Iterator[tuple[int, int, int, int]]:
    """The x, y, width and height of each long shape, once small breaks are closed. Both
    sizes are (pixels down, pixels across)."""
    closed = cv2.morphologyEx(ink, cv2.MORPH_CLOSE, np.ones(widest_break, np.uint8))
    long_shapes = cv2.morphologyEx(
        closed, cv2.MORPH_OPEN, np.ones(smallest_shape, np.uint8)
    )
    _, _, shapes, _ = cv2.connectedComponentsWithStats(long_shapes)
    for x, y, width, height, _ in shapes[1:]:
        yield x, y, width, height


def _runs_through_words(line: RuledLine, words: Sequence[Word]) -> bool:
    """A "line" that lies in words for much of its length is made of their letters."""
    length_in_words = sum(_length_inside_word(line, word) for word in words)
    return length_in_words > 0.3 * (line["width"] + line["height"])


def _length_inside_word(line: RuledLine, word: Word) -> float:
    height, width = word["bottom"] - word["top"], word["x1"] - word["x0"]
    if is_horizontal(line):
        margin = 0.1 * height
        crosses = word["top"] + margin < line["top"] < word["bottom"] - margin
        shared = min(line["x1"], word["x1"]) - max(line["x0"], word["x0"])
        return shared if crosses and shared > 0.5 * width else 0.0
    crosses = word["x0"] + 1 < line["x0"] < word["x1"] - 1
    shared = min(line["bottom"], word["bottom"]) - max(line["top"], word["top"])
    return shared if crosses and shared > 0.5 * height else 0.0


def _is_made_of_letter_sides(line: RuledLine, words: Sequence[Word]) -> bool:
    """Digits under each other, such as a column of 1s, can look like a broken line."""
    if is_horizontal(line) or line["solid_share"] > SOLID_SHARE:
        return False
    height_of_words_beside = sum(
        word["bottom"] - word["top"]
        for word in words
        if word["x0"] - 2 < line["x0"] < word["x1"] + 2
        and line["top"] < (word["top"] + word["bottom"]) / 2 < line["bottom"]
    )
    return 3.5 * height_of_words_beside >= line["bottom"] - line["top"]
