from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np

from datalyst.pdf.scan.text_rows import row_alignment

FEWEST_TEXTS = 12
FEWEST_NEIGHBOURS = 8
SMALLEST_CURL = 0.35
STEEPEST_CURL = 0.35
MOST_REMAINING_ERROR = 0.7
KEEP_FLAT = 1e-4
STEEPEST_TEXT = 0.2
# In heights of the text. Near neighbours first: a guess across a page not yet understood
# lands on another line. The last distance is the whole page, a few times to settle.
SEARCH_DISTANCES = (0, 4, 10, 25, 1000, 1000, 1000)


@dataclass(frozen=True)
class TextEnds:
    """The middle of the left and right side of each text, as rows of x and y."""

    left: np.ndarray
    right: np.ndarray
    text_height: float

    @property
    def both_sides(self) -> np.ndarray:
        return np.concatenate([self.left, self.right])

    @property
    def centres(self) -> np.ndarray:
        return (self.left + self.right) / 2


class PageCurl:
    """How far a curled page, or an open book, moves each place up or down.

    Text was printed on level lines, so the height difference between the two ends of a
    text, and between neighbours on a line, shows how the page curls. A smooth surface
    (a polynomial in x and y) is fitted to those differences."""

    def __init__(self, text_ends: TextEnds, width: float, height: float) -> None:
        self._centre = (width / 2, height / 2)
        self._lowest = text_ends.both_sides.min(axis=0)
        self._highest = text_ends.both_sides.max(axis=0)
        self._weights = np.zeros(self._powers_at(0, 0).shape[-1])

    @classmethod
    def detect(
        cls, corners_of_texts: Sequence, width: float, height: float
    ) -> "PageCurl | None":
        """Returns None for a flat page, or if the texts don't show a curl clearly."""
        text_ends = _ends_of_level_texts(corners_of_texts)
        if text_ends is None:
            return None
        curl = cls(text_ends, width, height)
        return (
            curl
            if curl._fit_surface(text_ends) and curl._is_believable(text_ends)
            else None
        )

    def shift_at(self, x, y):
        return self._powers_at(x, y) @ self._weights

    def _powers_at(self, x, y) -> np.ndarray:
        # Outside the text nothing is known: the nearest known place is used.
        x = np.clip(x, self._lowest[0], self._highest[0]) / self._centre[0] - 1
        y = np.clip(y, self._lowest[1], self._highest[1]) / self._centre[1] - 1
        return np.stack(
            [
                x**x_power * y**y_power
                for x_power in range(1, 6)
                for y_power in range(3 if x_power < 4 else 2)
            ],
            axis=-1,
        )

    def _fit_surface(self, ends: TextEnds) -> bool:
        terms_left = self._powers_at(ends.left[:, 0], ends.left[:, 1])
        terms_right = self._powers_at(ends.right[:, 0], ends.right[:, 1])
        is_wide = ends.right[:, 0] - ends.left[:, 0] > 2 * ends.text_height

        neighbours: list[tuple[int, int]] = []
        for distance in SEARCH_DISTANCES:
            neighbours = _neighbours_on_a_line(
                ends,
                left_heights=ends.left[:, 1] - terms_left @ self._weights,
                right_heights=ends.right[:, 1] - terms_right @ self._weights,
                farthest=distance * ends.text_height,
            )
            before, after = np.array(neighbours, dtype=int).reshape(-1, 2).T
            terms = np.concatenate(
                [
                    (terms_right - terms_left)[is_wide],
                    terms_left[after] - terms_right[before],
                ]
            )
            height_differences = np.concatenate(
                [
                    (ends.right - ends.left)[is_wide, 1],
                    ends.left[after, 1] - ends.right[before, 1],
                ]
            )
            self._weights = _solve_least_squares(terms, height_differences)

        remaining = np.abs(height_differences - terms @ self._weights).mean()
        is_explained = remaining < MOST_REMAINING_ERROR * (
            np.abs(height_differences).mean()
        )
        return len(neighbours) >= FEWEST_NEIGHBOURS and bool(is_explained)

    def _is_believable(self, ends: TextEnds) -> bool:
        shifts = self.shift_at(ends.both_sides[:, 0], ends.both_sides[:, 1])
        if float(np.ptp(shifts)) < SMALLEST_CURL * ends.text_height:
            return False
        return self._is_possible_for_paper() and self._aligns_rows_better(ends)

    def _is_possible_for_paper(self) -> bool:
        across = np.linspace(self._lowest[0], self._highest[0], 40)
        down = np.linspace(self._lowest[1], self._highest[1], 40)
        shifts = self.shift_at(*np.meshgrid(across, down))
        slope_across = np.abs(np.diff(shifts, axis=1)).max() / _spacing(across)
        slope_down = np.abs(np.diff(shifts, axis=0)).max() / _spacing(down)
        return bool(slope_across < STEEPEST_CURL and slope_down < STEEPEST_CURL)

    def _aligns_rows_better(self, ends: TextEnds) -> bool:
        # Columns that were only printed a little higher or lower look like a curl.
        x, y = ends.centres.T
        flattened = y - self.shift_at(x, y)
        return row_alignment(flattened, ends.text_height) > (
            row_alignment(y, ends.text_height)
        )


def _ends_of_level_texts(corners_of_texts: Sequence) -> TextEnds | None:
    """Leaves out slanted texts, such as a stamp or a watermark."""
    corners = np.array(corners_of_texts, dtype=float).reshape(-1, 4, 2)
    top_left, top_right, bottom_right, bottom_left = corners.swapaxes(0, 1)
    left, right = (top_left + bottom_left) / 2, (top_right + bottom_right) / 2
    along = right - left
    width, rise = along.T
    is_level = np.abs(rise) < STEEPEST_TEXT * width + 3
    if is_level.sum() < FEWEST_TEXTS:
        return None
    heights = (bottom_left - top_left)[is_level, 1]
    return TextEnds(left[is_level], right[is_level], float(np.median(heights)))


def _neighbours_on_a_line(
    ends: TextEnds,
    left_heights: np.ndarray,
    right_heights: np.ndarray,
    farthest: float,
) -> list[tuple[int, int]]:
    """Pairs of texts (by index) that are each other's nearest on the same line."""
    gaps = ends.left[None, :, 0] - ends.right[:, None, 0]
    height_differences = np.abs(left_heights[None, :] - right_heights[:, None])
    is_on_line = (
        (gaps > -ends.text_height)
        & (gaps < farthest)
        & (height_differences < 0.5 * ends.text_height)
    )
    distances = np.where(is_on_line, gaps + 4 * height_differences, np.inf)
    np.fill_diagonal(distances, np.inf)
    nearest_after = distances.argmin(axis=1)
    nearest_before = distances.argmin(axis=0)
    return [
        (before, int(after))
        for before, after in enumerate(nearest_after)
        if np.isfinite(distances[before, after]) and nearest_before[after] == before
    ]


def _solve_least_squares(terms: np.ndarray, values: np.ndarray) -> np.ndarray:
    # Without the small extra weight, few texts would give wild surfaces.
    damping = np.eye(terms.shape[1]) * KEEP_FLAT * max(1, len(terms))
    return np.linalg.solve(terms.T @ terms + damping, terms.T @ values)


def _spacing(places: np.ndarray) -> float:
    return max(1.0, places[1] - places[0])
