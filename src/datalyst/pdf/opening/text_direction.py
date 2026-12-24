import math

import pypdfium2
from pypdfium2 import raw

FEWEST_LETTERS = 25
MOST_LETTERS_CHECKED = 200
CLEAR_SHARE = 0.7


def turn_to_upright(page: pypdfium2.PdfPage) -> int:
    """How far to turn the page clockwise, in degrees, for its text to be upright."""
    text = page.get_textpage()
    letters = text.count_chars()
    if letters < FEWEST_LETTERS:
        return 0
    letters_by_angle = {0: 0, 90: 0, 180: 0, 270: 0}
    for i in range(0, letters, max(1, letters // MOST_LETTERS_CHECKED)):
        angle = math.degrees(raw.FPDFText_GetCharAngle(text.raw, i))
        if angle >= 0:
            letters_by_angle[(round(angle / 90) % 4) * 90] += 1
    text_angle = max(letters_by_angle, key=lambda angle: letters_by_angle[angle])
    is_clear = letters_by_angle[text_angle] > CLEAR_SHARE * (
        sum(letters_by_angle.values())
    )
    # WARNING: the angle is measured clockwise, so turning back means subtracting it.
    return (page.get_rotation() - text_angle) % 360 if is_clear else 0


def turn_page(page: pypdfium2.PdfPage, degrees: int) -> None:
    if degrees % 360:
        page.set_rotation((page.get_rotation() + degrees) % 360)
