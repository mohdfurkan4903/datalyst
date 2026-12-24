import io

import pdfplumber
import pypdfium2
from pypdfium2 import raw

from datalyst.pdf.layout.page_text import read_page_content, unknown_letter_share
from datalyst.pdf.opening.text_direction import turn_page, turn_to_upright
from datalyst.pdf.page_content import Box, TextPage

FEWEST_LETTERS_ON_TEXT_PAGE = 25
MOST_UNKNOWN_LETTERS = 0.05
SCAN_COVERS = 0.8
SMALLEST_SCAN = 0.05
MOST_DRAWN_SHAPES = 50


def read_text_pages(document: pypdfium2.PdfDocument, numbers: range) -> list[TextPage]:
    with_hidden_text = {n for n in numbers if _has_hidden_text(document[n - 1])}
    pages = []
    with pdfplumber.open(_upright_copy(document, numbers)) as pdf:
        for number, page in zip(numbers, pdf.pages, strict=True):
            pages.append(_read_page(page, number, number in with_hidden_text))
            page.close()
    return pages


def _read_page(page, number: int, has_hidden_text: bool) -> TextPage:
    # Some programs print letters twice to make them bold.
    page = page.dedupe_chars()
    text = "".join(character["text"] for character in page.chars)
    letters = len("".join(text.split()))
    is_scan = _is_scan(page, text, letters)
    if is_scan or letters == 0:
        return TextPage(
            number, is_scan, has_hidden_text=False, picture_boxes=[], content=None
        )
    return TextPage(
        number,
        is_scan=False,
        has_hidden_text=has_hidden_text,
        picture_boxes=_boxes_of_large_pictures(page),
        content=read_page_content(page, number),
    )


def _is_scan(page, text: str, letters: int) -> bool:
    if unknown_letter_share(text) > MOST_UNKNOWN_LETTERS:
        return True
    # Letters can also be drawn as shapes.
    has_picture = _largest_picture_share(page) > SMALLEST_SCAN
    return letters < FEWEST_LETTERS_ON_TEXT_PAGE and (
        has_picture or len(page.curves) > MOST_DRAWN_SHAPES
    )


def _boxes_of_large_pictures(page) -> list[Box]:
    """The pictures that are large enough to show a table. One that covers the whole page is
    its background."""
    if _largest_picture_share(page) > SCAN_COVERS:
        return []
    return [
        (image["x0"], image["top"], image["x1"], image["bottom"])
        for image in page.images
        if image["width"] > 0.3 * page.width and image["height"] > 0.06 * page.height
    ]


def _largest_picture_share(page) -> float:
    page_size = page.width * page.height or 1
    return max(
        (abs(image["width"] * image["height"]) / page_size for image in page.images),
        default=0.0,
    )


def _has_hidden_text(page: pypdfium2.PdfPage) -> bool:
    """Whether more texts are behind a scan, or invisible, than shown on top of it."""
    width, height = page.get_size()
    is_covered = False
    hidden = shown = 0
    for item in page.get_objects(max_depth=3):
        if item.type == raw.FPDF_PAGEOBJ_IMAGE:
            left, bottom, right, top = item.get_bounds()
            if (right - left) * (top - bottom) > SCAN_COVERS * width * height:
                is_covered = True
                # The picture covers all that was drawn before it.
                hidden, shown = hidden + shown, 0
        elif item.type == raw.FPDF_PAGEOBJ_TEXT:
            if _is_invisible(item):
                hidden += 1
            else:
                shown += 1
    return is_covered and hidden > shown


def _is_invisible(text: pypdfium2.PdfObject) -> bool:
    mode = raw.FPDFTextObj_GetTextRenderMode(text.raw)
    return mode == raw.FPDF_TEXTRENDERMODE_INVISIBLE


def _upright_copy(document: pypdfium2.PdfDocument, numbers: range) -> io.BytesIO:
    """A new, unprotected file with only these pages, and sideways text upright."""
    indexes = [number - 1 for number in numbers]
    if document.formenv:
        for index in indexes:
            page = document[index]
            raw.FPDFPage_Flatten(page.raw, raw.FLAT_NORMALDISPLAY)
            page.close()
    copy = pypdfium2.PdfDocument.new()
    copy.import_pages(document, indexes)
    for page in copy:
        turn_page(page, turn_to_upright(page))
    file = io.BytesIO()
    copy.save(file)
    file.seek(0)
    return file
