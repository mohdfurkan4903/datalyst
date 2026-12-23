from collections.abc import Sequence

from datalyst.pdf.page_content import Word
from datalyst.pdf.scan.page_leveler import PageLeveler
from datalyst.pdf.scan.recognized_text import RecognizedText, RecognizedWord

MARGIN_AROUND_LETTERS = 0.15
SMALLEST_SIZE = 0.1


def level_words(
    texts: Sequence[RecognizedText], leveler: PageLeveler, pixels_per_point: float
) -> list[Word]:
    """Words that were read as one text have the same ``text_id``."""
    return [
        {**word, "text_id": text_id}
        for text_id, text in enumerate(texts)
        for word in _words_of_text(text, leveler, pixels_per_point)
    ]


def _words_of_text(
    text: RecognizedText, leveler: PageLeveler, pixels_per_point: float
) -> list[Word]:
    parts = [word for word in text.words if word.text.strip()]
    if not parts:
        parts = [RecognizedWord(text.text, text.score, text.corners)]
    words: list[Word] = []
    for part in parts:
        word = _level_word(part, leveler, pixels_per_point)
        if words and _is_same_word(words[-1], word, text.text):
            _append(words[-1], word)
        else:
            words.append(word)
    return words


def _level_word(
    word: RecognizedWord, leveler: PageLeveler, pixels_per_point: float
) -> Word:
    top_left, top_right, bottom_right, bottom_left = (
        leveler.level_point(float(x), float(y)) for x, y in word.corners
    )
    top = (top_left[1] + top_right[1]) / 2 / pixels_per_point
    bottom = (bottom_right[1] + bottom_left[1]) / 2 / pixels_per_point
    margin = MARGIN_AROUND_LETTERS * (bottom - top)
    top, bottom = top + margin, bottom - margin
    left = (top_left[0] + bottom_left[0]) / 2 / pixels_per_point
    right = (top_right[0] + bottom_right[0]) / 2 / pixels_per_point
    return {
        "text": word.text,
        "x0": left,
        "x1": max(right, left + SMALLEST_SIZE),
        "top": top,
        "bottom": max(bottom, top + SMALLEST_SIZE),
        "score": float(word.score),
    }


def _is_same_word(before: Word, word: Word, whole_text: str) -> bool:
    # Chinese has no spaces, so its letters arrive one by one.
    gap = word["x0"] - before["x1"]
    is_close = gap < 0.12 * (word["bottom"] - word["top"])
    return is_close and f"{before['text']}{word['text']}" in whole_text


def _append(word: Word, next_part: Word) -> None:
    word["text"] += next_part["text"]
    word["x1"] = next_part["x1"]
    word["score"] = min(word["score"], next_part["score"])
