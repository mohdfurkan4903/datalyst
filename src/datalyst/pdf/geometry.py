from datalyst.pdf.page_content import Box, Word

FEWEST_SHARED = 0.3


def ranges_overlap(
    start: float, end: float, other_start: float, other_end: float
) -> bool:
    """Whether they share a clear part of the narrower one."""
    shared = min(end, other_end) - max(start, other_start)
    narrower = min(end - start, other_end - other_start)
    return shared > FEWEST_SHARED * max(1.0, narrower)


def middle_of(word: Word) -> tuple[float, float]:
    return (word["x0"] + word["x1"]) / 2, (word["top"] + word["bottom"]) / 2


def is_inside(point: tuple[float, float], box: Box) -> bool:
    x, y = point
    left, top, right, bottom = box
    return left <= x <= right and top <= y <= bottom


def is_word_inside(word: Word, box: Box) -> bool:
    return is_inside(middle_of(word), box)


def is_box_inside(inner: Box, outer: Box) -> bool:
    left, top, right, bottom = inner
    return is_inside(((left + right) / 2, (top + bottom) / 2), outer)
