"""Opens a PDF in a process of its own. A PDF is a program of sorts, sent by
anyone: one that hangs or fills the memory then takes only this process down.

    python -m datalyst.pdf.worker sheets|scans|image <file>   (options as JSON on stdin)
"""

import contextlib
import io
import json
import logging
import sys
from dataclasses import asdict
from typing import Any

MEMORY_BYTES = 3 * 1024**3
# Fewer letters than this on a page with a picture: the page is a scan.
FEW_LETTERS = 25
MOST_PIXELS = 4_000_000
SCALE = 200 / 72  # 200 dots per inch: small print stays readable
UNREADABLE = 0.05


class Refused(Exception):
    """The reason, as a word the caller has a sentence for."""


def main() -> None:
    _limit_memory()
    logging.disable(logging.ERROR)  # pdfminer reports every oddity
    command, path = sys.argv[1:3]
    options = json.loads(sys.stdin.read() or "{}")
    out = sys.stdout.buffer
    try:
        # Nothing a library prints may end up in the answer.
        with contextlib.redirect_stdout(sys.stderr):
            if command == "image":
                answer = _image(path, options)
            elif command == "scans":
                answer = json.dumps(_scans(path, options)).encode()
            else:
                answer = json.dumps(_sheets(path, options)).encode()
    except Refused as e:
        out.write(json.dumps({"refused": str(e)}).encode())
        sys.exit(3)
    out.write(answer)


def _limit_memory() -> None:
    with contextlib.suppress(ImportError, ValueError, OSError):
        import resource

        # Not on macOS, which refuses it.
        resource.setrlimit(resource.RLIMIT_AS, (MEMORY_BYTES, MEMORY_BYTES))


def _open(path: str, password: str | None):
    import pypdfium2

    try:
        document = pypdfium2.PdfDocument(path, password=password or None)
        if document.get_formtype():
            document.init_forms()  # shows what was typed into a form
        return document
    except pypdfium2.PdfiumError as e:
        if "password" in str(e).lower():
            raise Refused("wrong password" if password else "password") from e
        raise Refused("damaged") from e


def _sheets(path: str, options: dict) -> dict:
    password = options.get("password")
    document = _open(path, password)
    count = len(document)
    first = options.get("first") or 1
    last = min(options.get("last") or count, count)
    if count == 0 or first > last:
        raise Refused("no such page")
    if last - first + 1 > options["most"]:
        return {"page_count": count, "too_many": True, "pages": []}
    behind = [n for n in range(first, last + 1) if _text_behind(document[n - 1])]
    document = _straightened(document, first, last)

    import pdfplumber

    pages = []
    with pdfplumber.open(document) as pdf:
        for number, page in enumerate(pdf.pages, first):
            pages.append(_page(page, number, number in behind))
            page.close()
    return {"page_count": count, "too_many": False, "pages": pages}


def _scans(path: str, options: dict) -> dict:
    """What is on the scanned pages, read on this computer."""
    from datalyst.pdf.ocr import Reader

    document = _open(path, options.get("password"))
    reader = Reader()
    pages = []
    for number in options["pages"]:
        picture, scale = _picture(document[number - 1])
        sheet, turn, score = reader.sheet(picture, number, scale)
        pages.append(
            {"number": number, "sheet": asdict(sheet), "turn": turn, "score": score}
        )
    return {"pages": pages}


def _straightened(document, first: int, last: int) -> io.BytesIO:
    """Only the pages asked for, without the password, and with pages whose text
    runs sideways turned upright."""
    import pypdfium2

    if document.formenv:
        for index in range(first - 1, last):
            page = document[index]
            pypdfium2.raw.FPDFPage_Flatten(page.raw, pypdfium2.raw.FLAT_NORMALDISPLAY)
            page.close()
    chosen = pypdfium2.PdfDocument.new()
    chosen.import_pages(document, list(range(first - 1, last)))
    for page in chosen:
        if turn := _sideways(page):
            page.set_rotation((page.get_rotation() + turn) % 360)
    saved = io.BytesIO()
    chosen.save(saved)
    saved.seek(0)
    return saved


def _text_behind(page) -> bool:
    """Whether the page is a scan with the letters a program recognised hidden
    behind the picture, and not text on a picture."""
    from pypdfium2 import raw

    width, height = page.get_size()
    hidden = shown = 0
    covered = False
    for item in page.get_objects(max_depth=3):
        if item.type == raw.FPDF_PAGEOBJ_IMAGE:
            left, bottom, right, top = item.get_bounds()
            if (right - left) * (top - bottom) > 0.8 * width * height:
                covered, hidden, shown = True, hidden + shown, 0
        elif item.type == raw.FPDF_PAGEOBJ_TEXT:
            mode = raw.FPDFTextObj_GetTextRenderMode(item.raw)
            if mode == raw.FPDF_TEXTRENDERMODE_INVISIBLE:
                hidden += 1
            else:
                shown += 1
    return covered and hidden > shown


def _sideways(page) -> int:
    """How far to turn the page clockwise for its text to be upright."""
    import math

    from pypdfium2 import raw

    text = page.get_textpage()
    total = text.count_chars()
    if total < FEW_LETTERS:
        return 0
    turns = {0: 0, 90: 0, 180: 0, 270: 0}
    for index in range(0, total, max(1, total // 200)):
        angle = math.degrees(raw.FPDFText_GetCharAngle(text.raw, index))
        if angle >= 0:
            turns[round(angle / 90) % 4 * 90] += 1
    most = max(turns, key=lambda t: turns[t])
    upright = (most - page.get_rotation()) % 360
    # The angle is measured clockwise: turning back is the other way.
    return -upright % 360 if turns[most] > 0.7 * sum(turns.values()) else 0


def _page(page, number: int, behind: bool) -> dict[str, Any]:
    from datalyst.pdf.layout import read_sheet, unreadable_share

    page = page.dedupe_chars()  # bold made by printing twice
    text = "".join(c["text"] for c in page.chars)
    letters = len("".join(text.split()))
    pictures = _picture_share(page)
    kind = "text"
    if unreadable_share(text) > UNREADABLE:
        kind = "scan"
    elif letters < FEW_LETTERS and (pictures > 0.05 or len(page.curves) > 50):
        kind = "scan"  # letters can also be drawn as shapes
    elif not letters:
        kind = "empty"
    sheet = read_sheet(page, number) if kind == "text" else None
    return {
        "number": number,
        "kind": kind,
        # A scan with the letters a program recognised behind the picture.
        "recognised": kind == "text" and behind,
        "pictures": _pictures(page) if kind == "text" and pictures <= 0.8 else [],
        "sheet": asdict(sheet) if sheet else None,
    }


def _pictures(page) -> list[list[float]]:
    """Where pictures are that are large enough to show a table."""
    return [
        [i["x0"], i["top"], i["x1"], i["bottom"]]
        for i in page.images
        if i["width"] > 0.3 * page.width and i["height"] > 0.06 * page.height
    ]


def _picture_share(page) -> float:
    area = page.width * page.height or 1
    return max((abs(i["width"] * i["height"]) / area for i in page.images), default=0.0)


def _image(path: str, options: dict) -> bytes:
    document = _open(path, options.get("password"))
    number = options["page"]
    if not 1 <= number <= len(document):
        raise Refused("no such page")
    picture, _ = _picture(document[number - 1], options.get("turn") or 0)
    out = io.BytesIO()
    picture.save(out, "JPEG", quality=85)
    return out.getvalue()


def _picture(page, more: int = 0) -> tuple[Any, float]:
    """The page turned so that its text is upright, and its dots per point."""
    if turn := (_sideways(page) + more) % 360:
        page.set_rotation((page.get_rotation() + turn) % 360)
    width, height = page.get_size()
    scale = min(SCALE, (MOST_PIXELS / max(1.0, width * height)) ** 0.5)
    return page.render(scale=scale).to_pil().convert("RGB"), scale


if __name__ == "__main__":
    main()
