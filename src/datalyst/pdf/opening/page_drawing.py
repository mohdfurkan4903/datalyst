import io

import pypdfium2
from PIL.Image import Image

from datalyst.pdf.opening.text_direction import turn_page, turn_to_upright

DOTS_PER_INCH = 200
POINTS_PER_INCH = 72
# WARNING: an A4 page at 200 dots per inch has 3.9 million. For more dots, raise both.
MOST_PIXELS = 4_000_000


def draw_page(page: pypdfium2.PdfPage, turn: int = 0) -> tuple[Image, float]:
    """The page with its text upright, then turned by ``turn`` degrees, and how many pixels
    of the picture make up a point of the page."""
    turn_page(page, turn_to_upright(page) + turn)
    width, height = page.get_size()
    largest_scale = (MOST_PIXELS / max(1.0, width * height)) ** 0.5
    pixels_per_point = min(DOTS_PER_INCH / POINTS_PER_INCH, largest_scale)
    picture = page.render(scale=pixels_per_point).to_pil().convert("RGB")
    return picture, pixels_per_point


def to_jpeg(picture: Image) -> bytes:
    jpeg = io.BytesIO()
    picture.save(jpeg, "JPEG", quality=85)
    return jpeg.getvalue()
