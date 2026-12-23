from collections.abc import Iterable, Sequence

import cv2
import numpy as np

from datalyst.pdf.scan.page_curl import PageCurl
from datalyst.pdf.scan.recognized_text import RecognizedText
from datalyst.pdf.scan.text_rows import row_alignment

STRIPS = 48
TILT_STEPS_PER_UNIT = 2000
WIDEST_TILT = 160
WIDEST_TILT_CHANGE = 24
FEWEST_TEXTS_TO_ALIGN = 8
PIXELS_BETWEEN_SHIFTS = 16


class PageLeveler:
    """Moves points and pictures of a tilted or curled page to where they would be on a
    level one. ``_tilt`` is the slope at the middle of the page, and ``_tilt_change`` how
    much it grows with each pixel down, as in a photo taken from an angle."""

    def __init__(self, texts: Sequence[RecognizedText], image: np.ndarray) -> None:
        height, width = image.shape[:2]
        self._centre_x, self._centre_y = width / 2, height / 2
        self._curl: PageCurl | None = None
        self._tilt, self._tilt_change = self._tilt_of_text_lines(texts, image)
        self._align_rows(texts)
        level_corners = [
            [self.level_point(float(x), float(y)) for x, y in text.corners]
            for text in texts
        ]
        self._curl = PageCurl.detect(level_corners, width, height)

    def level_point(self, x, y):
        tilt_here = self._tilt + self._tilt_change * (y - self._centre_y)
        level_x = x + self._tilt * (y - self._centre_y)
        level_y = y - tilt_here * (x - self._centre_x)
        if self._curl:
            level_y = level_y - self._curl.shift_at(level_x, level_y)
        return level_x, level_y

    def level_image(self, grey: np.ndarray) -> np.ndarray:
        height, width = grey.shape
        columns = max(2, width // PIXELS_BETWEEN_SHIFTS)
        rows = max(2, height // PIXELS_BETWEEN_SHIFTS)
        # WARNING: these are the exact places cv2.resize assumes. With others, lines move
        # up to 7 pixels away from their words near the edges.
        x, y = np.meshgrid(
            (np.arange(columns) + 0.5) * width / columns - 0.5,
            (np.arange(rows) + 0.5) * height / rows - 0.5,
        )
        source_x, source_y = self._source_of(x, y)
        shift_x, shift_y = (
            cv2.resize(shift.astype(np.float32), (width, height))
            for shift in (source_x - x, source_y - y)
        )
        shift_x += np.arange(width, dtype=np.float32)
        shift_y += np.arange(height, dtype=np.float32)[:, None]
        return cv2.remap(grey, shift_x, shift_y, cv2.INTER_LINEAR, borderValue=255)

    def _source_of(self, x: np.ndarray, y: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """Where a level point comes from: the reverse of ``level_point``, found by
        correcting a guess a few times."""
        source_x, source_y = x.copy(), y.copy()
        for _ in range(4):
            reached_x, reached_y = self.level_point(source_x, source_y)
            source_x += x - reached_x
            source_y += y - reached_y
        return source_x, source_y

    def _tilt_of_text_lines(
        self, texts: Sequence[RecognizedText], image: np.ndarray
    ) -> tuple[float, float]:
        width = image.shape[1]
        ink = _text_ink_by_strip(texts, image)
        tilt = _clearest_tilt(ink, width, range(-WIDEST_TILT, WIDEST_TILT + 1))

        middle = ink.shape[1] // 2
        upper, lower = ink[:, :middle], ink[:, middle:]
        if min(upper.sum(), lower.sum()) <= 0.25 * ink.sum():
            return tilt, 0.0
        step = round(tilt * TILT_STEPS_PER_UNIT)
        nearby = range(step - WIDEST_TILT_CHANGE, step + WIDEST_TILT_CHANGE + 1)
        upper_tilt = _clearest_tilt(upper, width, nearby)
        lower_tilt = _clearest_tilt(lower, width, nearby)
        return (upper_tilt + lower_tilt) / 2, (lower_tilt - upper_tilt) / self._centre_y

    def _align_rows(self, texts: Sequence[RecognizedText]) -> None:
        """Turns the page a little further if that puts far apart texts on one line."""
        corners = np.array([text.corners for text in texts], dtype=float)
        text_height = float(np.median(np.abs(corners[:, 3, 1] - corners[:, 0, 1])))
        if len(texts) < FEWEST_TEXTS_TO_ALIGN or text_height <= 0:
            return
        centres = corners.mean(axis=1)
        across = centres[:, 0] - self._centre_x
        down = centres[:, 1] - self._centre_y

        best_score, best_tilt, best_change = -1.0, 0.0, 0.0
        for more_tilt in np.linspace(-0.004, 0.004, 17):
            for more_change in np.linspace(-0.004, 0.004, 9):
                tilt_change = self._tilt_change + more_change / self._centre_y
                tilt = self._tilt + more_tilt + tilt_change * down
                penalty = 1 - 12 * abs(more_tilt) - 12 * abs(more_change)
                score = row_alignment(down - tilt * across, text_height) * penalty
                if score > best_score:
                    best_score = score
                    best_tilt = float(more_tilt)
                    best_change = float(more_change / self._centre_y)
        self._tilt += best_tilt
        self._tilt_change += best_change


def _text_ink_by_strip(
    texts: Sequence[RecognizedText], image: np.ndarray
) -> np.ndarray:
    """The dark pixels of each row of pixels, for strips from left to right. Only inside
    texts: shadows at the edge of the paper would hide the tilt."""
    grey = cv2.cvtColor(np.ascontiguousarray(image), cv2.COLOR_RGB2GRAY)
    ink = cv2.adaptiveThreshold(
        grey, 1, cv2.ADAPTIVE_THRESH_MEAN_C, cv2.THRESH_BINARY_INV, 35, 15
    )
    is_text = np.zeros_like(ink)
    for text in texts:
        cv2.fillPoly(is_text, [np.asarray(text.corners, dtype=np.int32)], 1)
    strips = np.array_split(ink * is_text, STRIPS, axis=1)
    return np.stack([strip.sum(axis=1, dtype=np.float32) for strip in strips])


def _clearest_tilt(ink: np.ndarray, width: int, steps: range) -> float:
    """The tilt at which rows of text and the gaps between them differ the most."""
    strip_centres = (np.arange(len(ink)) + 0.5) / len(ink) * width - width / 2
    best_score, best_tilt = -1.0, 0.0
    for tilt in _from_the_middle_outwards(steps):
        level_ink = sum(
            np.roll(strip, -round(tilt * x))
            for strip, x in zip(ink, strip_centres, strict=True)
        )
        score = float((np.diff(level_ink) ** 2).sum())
        if score > best_score:
            best_score, best_tilt = score, tilt
    return best_tilt


def _from_the_middle_outwards(steps: range) -> Iterable[float]:
    # With too little text to tell, the first tilt wins: it has to be the middle one.
    middle = steps[len(steps) // 2]
    ordered = sorted(steps, key=lambda step: abs(step - middle))
    return [step / TILT_STEPS_PER_UNIT for step in ordered]
