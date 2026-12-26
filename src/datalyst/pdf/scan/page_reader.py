from collections.abc import Sequence

import numpy as np
from PIL.Image import Image

from datalyst.pdf.page_content import PageContent, ScannedPage
from datalyst.pdf.scan.long_page import is_too_long_to_read
from datalyst.pdf.scan.page_leveler import PageLeveler
from datalyst.pdf.scan.page_words import level_words
from datalyst.pdf.scan.recognized_text import (
    RecognizedText,
    average_score,
    letter_count,
)
from datalyst.pdf.scan.show_through import separate_show_through
from datalyst.pdf.scan.speckle import remove_speckle
from datalyst.pdf.scan.strong_tilt import strong_tilt, turned_back
from datalyst.pdf.scan.tables_from_lines import add_ruled_tables
from datalyst.pdf.scan.text_recognizer import TextRecognizer, turned_clockwise

DARK = 128
MOST_DUST_PIXELS = 20
MOST_DUST_SHARE = 0.003
BETTER_SCORE = 0.004
FEWEST_LETTERS_KEPT = 0.95
# The score of a page without text: nothing to miss, or nothing could be read.
BLANK_PAGE_SCORE, UNREADABLE_PAGE_SCORE = 1.0, 0.0


class ScannedPageReader:
    def __init__(self) -> None:
        self._recognizer = TextRecognizer()

    def read(self, picture: Image, number: int, pixels_per_point: float) -> ScannedPage:
        image = np.asarray(picture.convert("RGB"))
        if is_too_long_to_read(image):
            is_blank = _is_dark(image).sum() <= MOST_DUST_PIXELS
            return _page_without_text(image, number, pixels_per_point, 0, is_blank)

        texts, image, turn = self._read_clearest(image)
        if tilt := strong_tilt(texts):
            image = turned_back(image, tilt)
            texts = self._recognizer.read(image)
        if not texts:
            is_blank = _is_dark(image).mean() < MOST_DUST_SHARE
            return _page_without_text(image, number, pixels_per_point, turn, is_blank)

        printed, show_through = separate_show_through(
            texts, image, self._recognizer.mirrored_score
        )
        leveler = PageLeveler(printed, image)
        content = _empty_page(image, number, pixels_per_point)
        content.words = level_words(printed, leveler, pixels_per_point)
        content.show_through_texts = [text.text for text in show_through]
        add_ruled_tables(content, image, leveler, pixels_per_point)
        return ScannedPage(content, turn, average_score(printed))

    def _read_clearest(
        self, image: np.ndarray
    ) -> tuple[list[RecognizedText], np.ndarray, int]:
        """Reads the page without its speckle, or as it is where that reads better: the
        dots of a printed grey look like speckle, but are part of the letters."""
        cleaned = remove_speckle(image)
        texts, turn = self._recognizer.read_upright(cleaned)
        upright = turned_clockwise(image, turn)
        had_speckle = cleaned is not image
        if not had_speckle:
            return texts, upright, turn
        texts_with_speckle = self._recognizer.read(upright)
        if _reads_better(texts_with_speckle, texts):
            return texts_with_speckle, upright, turn
        return texts, turned_clockwise(cleaned, turn), turn


def _reads_better(
    texts: Sequence[RecognizedText], others: Sequence[RecognizedText]
) -> bool:
    return average_score(texts) > average_score(others) + BETTER_SCORE and (
        letter_count(texts) > FEWEST_LETTERS_KEPT * letter_count(others)
    )


def _is_dark(image: np.ndarray) -> np.ndarray:
    return image.min(axis=2) < DARK


def _empty_page(image: np.ndarray, number: int, pixels_per_point: float) -> PageContent:
    height, width = image.shape[:2]
    return PageContent(number, width / pixels_per_point, height / pixels_per_point, [])


def _page_without_text(
    image: np.ndarray, number: int, pixels_per_point: float, turn: int, is_blank: bool
) -> ScannedPage:
    content = _empty_page(image, number, pixels_per_point)
    return ScannedPage(
        content, turn, BLANK_PAGE_SCORE if is_blank else UNREADABLE_PAGE_SCORE
    )
