import os

import numpy as np
import onnxruntime
from rapidocr import RapidOCR

from datalyst.pdf.scan.confidence import READABLE_PAGE_SCORE
from datalyst.pdf.scan.long_page import is_long, split_long_page
from datalyst.pdf.scan.recognized_text import (
    RecognizedText,
    RecognizedWord,
    average_score,
)

MOST_THREADS = 4
CERTAIN_PAGE_SCORE = 0.95
CLEARLY_BETTER = 0.02


class TextRecognizer:
    def __init__(self) -> None:
        # WARNING: without this, the library reports its use to its makers.
        onnxruntime.disable_telemetry_events()
        threads = min(MOST_THREADS, os.cpu_count() or 1)
        self._engine = RapidOCR(
            params={
                "Global.log_level": "critical",
                "Global.use_cls": False,
                "EngineConfig.onnxruntime.intra_op_num_threads": threads,
                "EngineConfig.onnxruntime.inter_op_num_threads": 1,
            }
        )

    def read_upright(self, image: np.ndarray) -> tuple[list[RecognizedText], int]:
        """Returns the texts, and the clockwise turn in degrees that made them upright."""
        texts = self.read(image)
        tall_texts = sum(text.is_taller_than_wide for text in texts)
        is_sideways = tall_texts > 0.5 * len(texts)
        if texts and not is_sideways and average_score(texts) >= READABLE_PAGE_SCORE:
            return texts, 0

        best_texts, best_turn = texts, 0
        for turn in (90, 270) if is_sideways else (180,):
            turned_texts = self.read(turned_clockwise(image, turn))
            is_better = (
                average_score(turned_texts) > average_score(best_texts) + CLEARLY_BETTER
            )
            is_first_turn_of_sideways_page = is_sideways and best_turn == 0
            if is_better or is_first_turn_of_sideways_page:
                best_texts, best_turn = turned_texts, turn
            if average_score(best_texts) >= CERTAIN_PAGE_SCORE:
                break
        return best_texts, best_turn

    def read(self, image: np.ndarray) -> list[RecognizedText]:
        height, width = image.shape[:2]
        if not is_long(image):
            return self._read_in_one_go(image)
        if height > width:
            return [
                text.moved(right=0, down=top)
                for top, bottom in split_long_page(image)
                for text in self._read_in_one_go(image[top:bottom])
            ]
        return [
            text.moved(right=left, down=0)
            for left, right in split_long_page(image.swapaxes(0, 1))
            for text in self._read_in_one_go(image[:, left:right])
        ]

    def mirrored_score(self, crop: np.ndarray) -> float:
        # WARNING: the engine remembers the options of its last call. Always pass all.
        result = self._engine(
            np.ascontiguousarray(crop[:, ::-1]),
            use_det=False,
            use_cls=False,
            use_rec=True,
            return_word_box=False,
        )
        return float(result.scores[0]) if result.scores else 0.0

    def _read_in_one_go(self, image: np.ndarray) -> list[RecognizedText]:
        result = self._engine(
            np.ascontiguousarray(image),
            use_det=True,
            use_cls=False,
            use_rec=True,
            return_word_box=True,
        )
        if result.boxes is None:
            return []
        words_of_texts = result.word_results or [()] * len(result.txts)
        return [
            RecognizedText(
                text, float(score), corners, [RecognizedWord(*word) for word in words]
            )
            for corners, text, score, words in zip(
                result.boxes, result.txts, result.scores, words_of_texts, strict=True
            )
            if text.strip()
        ]


def turned_clockwise(image: np.ndarray, degrees: int) -> np.ndarray:
    return np.ascontiguousarray(np.rot90(image, (-degrees) // 90))
