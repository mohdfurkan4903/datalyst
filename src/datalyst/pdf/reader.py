"""Reads the tables of a PDF as drafts. Nothing is stored: a person checks them, and only
what they approve is uploaded, as a ``.pdf.json`` file."""

from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

from datalyst.core.exceptions import ConfigurationError
from datalyst.pdf.ai_model.scan_reading import ReadPicture, read_scans_with_ai
from datalyst.pdf.drafts.draft_table import DraftTable, draft_tables
from datalyst.pdf.layout.table_finder import find_tables
from datalyst.pdf.page_content import Grid, ScannedPage, TextPage
from datalyst.pdf.page_numbers import pages_are, parse_page_range
from datalyst.pdf.scan.confidence import READABLE_PAGE_SCORE
from datalyst.pdf.scan_doubts import (
    add_doubts_of_hidden_text,
    add_doubts_of_scan,
    add_doubts_of_second_reading,
)
from datalyst.pdf.tables_in_pictures import find_tables_in_pictures
from datalyst.pdf.worker_client import PdfFile

MOST_PAGES = 100
MOST_SCANS = 30

SCANS_OFF = (
    "An admin can let the AI model read them: Advanced, Uploads, "
    '"Read scanned PDFs with the AI model".'
)


@dataclass
class PdfTables:
    """``notes`` say what was left out and why. ``turns`` holds the pages scanned the wrong
    way round, and how far to turn them clockwise."""

    page_count: int
    tables: list[DraftTable]
    notes: list[str] = field(default_factory=list)
    turns: dict[int, int] = field(default_factory=dict)


def read_pdf(
    path: Path,
    filename: str,
    password: str | None = None,
    pages: str | None = None,
    read_picture: ReadPicture | None = None,
    why_not: str = SCANS_OFF,
) -> PdfTables:
    """``read_picture`` lets the AI model read a picture of a scanned page. Without it,
    pages that can't be read on this server are named in the notes, with ``why_not``."""
    file = PdfFile(path, filename, password)
    page_count, text_pages = file.read_text_pages(parse_page_range(pages), MOST_PAGES)
    if text_pages is None:
        raise ConfigurationError(
            f"'{filename}' has {page_count} pages. Choose up to {MOST_PAGES} at a time, "
            "such as 12-40."
        )
    scans = [page.number for page in text_pages if page.is_scan]
    _refuse_too_many_scans(scans, filename)

    ai_grids, notes = [], []
    left_to_read = scans
    if scans and read_picture:
        ai_grids, left_to_read = read_scans_with_ai(file, scans, read_picture)
        if left_to_read:
            notes.append(_ai_failed_note(left_to_read))
    read_by_ai = set(scans) - set(left_to_read)

    scanned_pages = file.read_scanned_pages(_pages_to_read_as_scans(text_pages))
    if left_to_read and not scanned_pages:
        notes.append(
            f"{pages_are(left_to_read)} scanned, so there is no text to read. {why_not}"
        )
    hard_to_read = [
        number
        for number in left_to_read
        if number in scanned_pages and scanned_pages[number].score < READABLE_PAGE_SCORE
    ]
    if hard_to_read:
        notes.append(f"{pages_are(hard_to_read)} hard to read. {why_not}")

    grids = [
        *_find_grids(text_pages, scanned_pages, read_by_ai),
        *_checked_ai_grids(ai_grids, scanned_pages),
    ]
    grids.sort(key=lambda grid: grid.page)
    turns = {number: page.turn for number, page in scanned_pages.items() if page.turn}
    return PdfTables(page_count, draft_tables(grids, filename), notes, turns)


def _refuse_too_many_scans(scans: Sequence[int], filename: str) -> None:
    if len(scans) > MOST_SCANS:
        raise ConfigurationError(
            f"'{filename}' has {len(scans)} scanned pages. Choose up to "
            f"{MOST_SCANS} at a time, such as {scans[0]}-{scans[MOST_SCANS - 1]}."
        )


def _ai_failed_note(unread: Sequence[int]) -> str:
    return (
        f"{pages_are(unread)} scanned, and the AI model could not read "
        f"{'it' if len(unread) == 1 else 'them'}. The model may be busy, or may not "
        "accept pictures."
    )


def _pages_to_read_as_scans(text_pages: Sequence[TextPage]) -> list[int]:
    """The scans, then as many as allowed of the pages that have a scan on them: with the
    text another program recognised, which is often out of place, or a pasted picture."""
    scans = [page.number for page in text_pages if page.is_scan]
    hidden_text = [page.number for page in text_pages if page.has_hidden_text]
    pictures = [
        page.number
        for page in text_pages
        if page.picture_boxes and not page.has_hidden_text
    ]
    with_scan_on_them = [*hidden_text, *pictures][: MOST_SCANS - len(scans)]
    return sorted([*scans, *with_scan_on_them])


def _find_grids(
    text_pages: Sequence[TextPage],
    scanned_pages: dict[int, ScannedPage],
    read_by_ai: set[int],
) -> list[Grid]:
    """The tables in the text of the pages, or in their scan where that reads better."""
    contents = []
    grids_in_pictures: list[Grid] = []
    read_as_scan: set[int] = set()
    text_from_other_program: set[int] = set()
    for page in text_pages:
        scan = scanned_pages.get(page.number)
        content = page.content
        if page.is_scan:
            content = scan.content if scan and page.number not in read_by_ai else None
            read_as_scan.add(page.number)
        elif page.has_hidden_text:
            if scan and scan.score >= READABLE_PAGE_SCORE:
                content = scan.content
                read_as_scan.add(page.number)
            else:
                text_from_other_program.add(page.number)
        elif scan:
            grids_in_pictures += find_tables_in_pictures(
                scan.content, page.picture_boxes
            )
        if content:
            contents.append(content)

    grids = find_tables(contents)
    for grid in grids:
        if grid.page in text_from_other_program:
            add_doubts_of_hidden_text(grid)
        elif grid.page in read_as_scan:
            add_doubts_of_scan(grid, scanned_pages[grid.page].content)
    for grid in grids_in_pictures:
        add_doubts_of_scan(grid, scanned_pages[grid.page].content)
    return [*grids, *grids_in_pictures]


def _checked_ai_grids(
    ai_grids: Sequence[Grid], scanned_pages: dict[int, ScannedPage]
) -> list[Grid]:
    for grid in ai_grids:
        if grid.page in scanned_pages:
            add_doubts_of_second_reading(grid, scanned_pages[grid.page].content)
    return list(ai_grids)


def page_picture(
    path: Path, filename: str, page: int, password: str | None, turn: int = 0
) -> bytes:
    return PdfFile(path, filename, password).page_picture(page, turn)
