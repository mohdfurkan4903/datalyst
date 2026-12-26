"""Turns a page that lies very crooked. The text on it can be read, but its rows run
into each other, and the ``PageLeveler`` only looks for a slight tilt."""

import math
from collections.abc import Sequence

import cv2
import numpy as np

from datalyst.pdf.scan.recognized_text import RecognizedText

STRONG_TILT_DEGREES = 3.5
# Beyond this the page counts as one that lies on its side.
MOST_TILT_DEGREES = 40
FEWEST_WIDE_TEXTS = 4
# A wide text tells its direction well, a single letter does not.
WIDE = 3


def strong_tilt(texts: Sequence[RecognizedText]) -> float | None:
    """How far the text lies turned clockwise, in degrees; None if hardly at all."""
    degrees = [
        math.degrees(math.atan2(right[1] - left[1], right[0] - left[0]))
        for left, right, _, _ in (text.corners for text in texts if _is_wide(text))
    ]
    if len(degrees) < FEWEST_WIDE_TEXTS:
        return None
    tilt = float(np.median(degrees))
    if STRONG_TILT_DEGREES <= abs(tilt) <= MOST_TILT_DEGREES:
        return tilt
    return None


def turned_back(image: np.ndarray, tilt: float) -> np.ndarray:
    """The page without its tilt, on paper large enough for its corners."""
    height, width = image.shape[:2]
    turn = cv2.getRotationMatrix2D((width / 2, height / 2), tilt, 1.0)
    cos, sin = abs(turn[0, 0]), abs(turn[0, 1])
    new_width = round(height * sin + width * cos)
    new_height = round(height * cos + width * sin)
    turn[0, 2] += (new_width - width) / 2
    turn[1, 2] += (new_height - height) / 2
    return cv2.warpAffine(
        image,
        turn,
        (new_width, new_height),
        flags=cv2.INTER_CUBIC,
        borderValue=(255, 255, 255),
    )


def _is_wide(text: RecognizedText) -> bool:
    top_left, top_right, _, bottom_left = np.asarray(text.corners, dtype=float)
    width = np.linalg.norm(top_right - top_left)
    return bool(width > WIDE * np.linalg.norm(bottom_left - top_left))
