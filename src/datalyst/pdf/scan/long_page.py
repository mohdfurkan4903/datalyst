from itertools import pairwise

import numpy as np

LONG_SIDE_RATIO = 4
UNREADABLE_SIDE_RATIO = 40
SMALLEST_PART = 800


def is_long(image: np.ndarray) -> bool:
    height, width = image.shape[:2]
    return max(height, width) > LONG_SIDE_RATIO * min(height, width)


def is_too_long_to_read(image: np.ndarray) -> bool:
    height, width = image.shape[:2]
    return max(height, width) > UNREADABLE_SIDE_RATIO * min(height, width)


def split_long_page(image: np.ndarray) -> list[tuple[int, int]]:
    """Returns the top and bottom of each part, cut where the page is emptiest."""
    height, width = image.shape[:2]
    part_height = max(3 * width, SMALLEST_PART)
    ink = _ink_of_each_row(image)
    cuts = [0]
    while height - cuts[-1] > 1.4 * part_height:
        earliest = cuts[-1] + int(0.7 * part_height)
        latest = earliest + int(0.6 * part_height)
        cuts.append(earliest + int(ink[earliest:latest].argmin()))
    return list(pairwise([*cuts, height]))


def _ink_of_each_row(image: np.ndarray) -> np.ndarray:
    grey = _without_column_lines(image.mean(axis=2))
    ink = np.ptp(np.percentile(grey, (2, 90), axis=1), axis=0)
    return np.convolve(ink, np.ones(9) / 9, mode="same")


def _without_column_lines(grey: np.ndarray) -> np.ndarray:
    is_light = np.percentile(grey, 40, axis=0) > np.percentile(grey, 80) - 60
    return grey[:, is_light] if is_light.mean() > 0.5 else grey
