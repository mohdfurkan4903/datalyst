"""Opens a PDF in a process of its own. A PDF can come from anyone, and one that hangs or
fills the memory then takes only this process down.

Its arguments are read-text, read-scans or draw-page, and the file. The options are read as JSON from the input."""

import json
import logging
import sys
from dataclasses import asdict
from typing import IO, Any

from datalyst.core import isolated
from datalyst.pdf.opening.refusal import Refused

# Linux counts the memory that is set aside, not what is used: scans use under 1 GB.
MOST_MEMORY = 4 * 1024**3

Options = dict[str, Any]


def main(arguments: list[str], answers: IO[bytes]) -> None:
    logging.disable(logging.ERROR)
    command, path = arguments
    isolated.limit(MOST_MEMORY, read=[path])
    options = json.loads(sys.stdin.read() or "{}")
    try:
        answer = COMMANDS[command](path, options)
    except Refused as refusal:
        answers.write(json.dumps({"refused": str(refusal)}).encode())
        sys.exit(isolated.REFUSED)
    answers.write(answer)


# WARNING: import what reads a PDF inside the commands only. It has to load after
# isolated.limit has locked this process.


def _read_text(path: str, options: Options) -> bytes:
    from datalyst.pdf.opening.document import open_document, page_numbers_in_range
    from datalyst.pdf.opening.text_pages import read_text_pages

    document = open_document(path, options["password"])
    numbers = page_numbers_in_range(document, options["first"], options["last"])
    pages = None
    if len(numbers) <= options["most_pages"]:
        pages = [asdict(page) for page in read_text_pages(document, numbers)]
    return json.dumps({"page_count": len(document), "pages": pages}).encode()


def _read_scans(path: str, options: Options) -> bytes:
    from datalyst.pdf.opening.document import open_document
    from datalyst.pdf.opening.page_drawing import draw_page
    from datalyst.pdf.scan.page_reader import ScannedPageReader

    document = open_document(path, options["password"])
    reader = ScannedPageReader()
    pages = []
    for number in options["numbers"]:
        picture, pixels_per_point = draw_page(document[number - 1])
        pages.append(asdict(reader.read(picture, number, pixels_per_point)))
    return json.dumps({"pages": pages}).encode()


def _draw_page(path: str, options: Options) -> bytes:
    from datalyst.pdf.opening.document import open_document, page_numbers_in_range
    from datalyst.pdf.opening.page_drawing import draw_page, to_jpeg

    document = open_document(path, options["password"])
    number = options["number"]
    if number not in page_numbers_in_range(document, None, None):
        raise Refused("no such page")
    picture, _ = draw_page(document[number - 1], options["turn"])
    return to_jpeg(picture)


COMMANDS = {
    "read-text": _read_text,
    "read-scans": _read_scans,
    "draw-page": _draw_page,
}
