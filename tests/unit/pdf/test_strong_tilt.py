import math

import numpy as np
import pytest

from datalyst.pdf.scan.recognized_text import RecognizedText
from datalyst.pdf.scan.strong_tilt import strong_tilt, turned_back


def _text(degrees, x=0.0, width=200.0, height=20.0):
    cos, sin = math.cos(math.radians(degrees)), math.sin(math.radians(degrees))
    right, down = np.array([cos, sin]) * width, np.array([-sin, cos]) * height
    start = np.array([x, 0.0])
    corners = [start, start + right, start + right + down, start + down]
    return RecognizedText("some words", 0.9, corners)


@pytest.mark.parametrize("degrees", [-20, -5, 5, 12])
def test_a_strong_tilt_is_measured(degrees):
    texts = [_text(degrees + off) for off in (-1, 0, 0, 1)] + [_text(80)]
    assert strong_tilt(texts) == pytest.approx(degrees, abs=0.6)


@pytest.mark.parametrize("degrees", [0, 2, -3, 60])
def test_a_slight_tilt_and_a_page_on_its_side_are_left_to_others(degrees):
    assert strong_tilt([_text(degrees)] * 5) is None


def test_too_little_text_says_nothing():
    assert strong_tilt([_text(10)] * 3) is None
    assert strong_tilt([_text(10, width=25)] * 9) is None


def test_a_page_is_turned_back_with_all_its_corners():
    page = np.full((300, 200, 3), 255, np.uint8)
    # A line that falls by 10 degrees to the right, and a dot in a corner.
    for x in range(20, 180):
        y = round(100 + (x - 20) * math.tan(math.radians(10)))
        page[y - 1 : y + 2, x] = 0
    page[:6, :6] = 0
    level = turned_back(page, 10)
    assert level.shape[0] > 300 and level.shape[1] > 200
    dark = level.min(axis=2) < 128
    assert dark.sum(axis=1).max() > 140  # the line lies in one row
    assert dark[:, :60].any()  # the dot is still there
