from collections.abc import Sequence
from dataclasses import dataclass, replace
from typing import Any

import numpy as np

Corners = Any


@dataclass(frozen=True)
class RecognizedWord:
    text: str
    score: float
    corners: Corners


@dataclass(frozen=True)
class RecognizedText:
    text: str
    score: float
    corners: Corners
    words: Sequence[RecognizedWord] = ()

    @property
    def is_taller_than_wide(self) -> bool:
        top_left, top_right, _, bottom_left = self.corners
        width = abs(top_right[0] - top_left[0]) + abs(top_right[1] - top_left[1])
        height = abs(bottom_left[0] - top_left[0]) + abs(bottom_left[1] - top_left[1])
        return height > 1.2 * width

    def moved(self, right: float, down: float) -> "RecognizedText":
        def move(corners: Corners) -> np.ndarray:
            return np.asarray(corners, dtype=float) + (right, down)

        words = [replace(word, corners=move(word.corners)) for word in self.words]
        return replace(self, corners=move(self.corners), words=words)

    def with_score_at_most(self, highest: float) -> "RecognizedText":
        words = [replace(word, score=min(word.score, highest)) for word in self.words]
        return replace(self, score=min(self.score, highest), words=words)


def letter_count(texts: Sequence[RecognizedText]) -> int:
    return sum(len(text.text) for text in texts)


def average_score(texts: Sequence[RecognizedText]) -> float:
    letters = letter_count(texts)
    if not letters:
        return 0
    return sum(text.score * len(text.text) for text in texts) / letters
