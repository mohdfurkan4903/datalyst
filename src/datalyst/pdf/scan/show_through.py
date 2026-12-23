from collections.abc import Callable, Sequence

import numpy as np

from datalyst.pdf.scan.confidence import CONFIDENT_WORD_SCORE
from datalyst.pdf.scan.recognized_text import RecognizedText

PALE_SHARE = 0.35
CLEAR_MIRROR_GAIN = 0.1
POSSIBLE_MIRROR_GAIN = 0.02
FEWEST_TO_TRUST_POSSIBLE_GAIN = 3
DOUBTFUL_SCORE = CONFIDENT_WORD_SCORE - 0.1

MirroredScore = Callable[[np.ndarray], float]


def separate_show_through(
    texts: Sequence[RecognizedText], image: np.ndarray, mirrored_score: MirroredScore
) -> tuple[list[RecognizedText], list[RecognizedText]]:
    """Returns the texts printed on this side, and those showing through from the back:
    pale, and easier to read in a mirror."""
    mirror_gains = _mirror_gains_of_pale_texts(texts, image, mirrored_score)
    mirrored = {i for i, gain in mirror_gains.items() if gain > CLEAR_MIRROR_GAIN}
    if not any(_proves_show_through(texts[i]) for i in mirrored):
        return list(texts), []

    printed, show_through = [], []
    for i, text in enumerate(texts):
        gain = mirror_gains.get(i)
        if i in mirrored:
            show_through.append(text)
        elif gain is None or gain <= -POSSIBLE_MIRROR_GAIN:
            printed.append(text)
        elif (
            gain > POSSIBLE_MIRROR_GAIN
            and _has_letters(text)
            and len(mirrored) >= FEWEST_TO_TRUST_POSSIBLE_GAIN
        ):
            show_through.append(text)
        else:
            printed.append(text.with_score_at_most(DOUBTFUL_SCORE))
    return printed, show_through


def _mirror_gains_of_pale_texts(
    texts: Sequence[RecognizedText], image: np.ndarray, mirrored_score: MirroredScore
) -> dict[int, float]:
    crops = [_crop(image, text) for text in texts]
    darkness = [_ink_darkness(crop) for crop in crops]
    printed_darkness = float(np.percentile(darkness, 85))
    return {
        i: mirrored_score(crop) - texts[i].score
        for i, crop in enumerate(crops)
        if crop.size and darkness[i] < PALE_SHARE * printed_darkness
    }


def _crop(image: np.ndarray, text: RecognizedText) -> np.ndarray:
    corners = np.asarray(text.corners).astype(int)
    left, top = corners.min(axis=0).clip(0)
    right, bottom = corners.max(axis=0)
    return image[top : bottom + 1, left : right + 1]


def _ink_darkness(crop: np.ndarray) -> float:
    margin = len(crop) // 4
    middle = crop[margin : len(crop) - margin].mean(axis=2)
    if not middle.size:
        return 0
    paper, ink = np.percentile(middle, (90, 3))
    return float(paper - ink)


def _proves_show_through(text: RecognizedText) -> bool:
    # WARNING: 0, 8 and 101 look the same in a mirror. Short texts prove nothing.
    return len(text.text.strip()) > 2


def _has_letters(text: RecognizedText) -> bool:
    return any(character.isalpha() for character in text.text)
