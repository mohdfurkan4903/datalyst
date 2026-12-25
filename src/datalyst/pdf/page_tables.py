from collections.abc import Sequence

from datalyst.pdf.layout.table_finder import find_tables
from datalyst.pdf.page_content import Grid, PageContent, ScannedPage, TextPage
from datalyst.pdf.scan.confidence import READABLE_PAGE_SCORE
from datalyst.pdf.scan_doubts import add_doubts_of_hidden_text, add_doubts_of_scan
from datalyst.pdf.tables_in_pictures import find_tables_in_pictures


def pages_to_read_as_scans(text_pages: Sequence[TextPage], most: int) -> list[int]:
    """The scans, then as many as allowed of the pages that have a scan on them: with the
    text another program recognised, which is often out of place, or a pasted picture."""
    scans = [page.number for page in text_pages if page.is_scan]
    hidden_text = [page.number for page in text_pages if page.has_hidden_text]
    pictures = [page.number for page in text_pages if _has_pasted_picture(page)]
    with_scan_on_them = [*hidden_text, *pictures][: most - len(scans)]
    return sorted([*scans, *with_scan_on_them])


def find_page_grids(
    text_pages: Sequence[TextPage], scanned_pages: dict[int, ScannedPage]
) -> list[Grid]:
    """The tables in the text of the pages, or in their scan where that reads better."""
    contents: list[PageContent] = []
    scans_used: dict[int, PageContent] = {}
    for page in text_pages:
        content = page.content
        scan = scanned_pages.get(page.number)
        if scan and _reads_better_as_scan(page, scan):
            content = scans_used[page.number] = scan.content
        if content:
            contents.append(content)
    grids = find_tables(contents)

    with_hidden_text = {page.number for page in text_pages if page.has_hidden_text}
    for grid in grids:
        if grid.page in scans_used:
            add_doubts_of_scan(grid, scans_used[grid.page])
        elif grid.page in with_hidden_text:
            add_doubts_of_hidden_text(grid)
    return [*grids, *_grids_in_pasted_pictures(text_pages, scanned_pages)]


def _reads_better_as_scan(page: TextPage, scan: ScannedPage) -> bool:
    if page.has_hidden_text:
        return scan.score >= READABLE_PAGE_SCORE
    return page.is_scan


def _grids_in_pasted_pictures(
    text_pages: Sequence[TextPage], scanned_pages: dict[int, ScannedPage]
) -> list[Grid]:
    grids = []
    for page in text_pages:
        scan = scanned_pages.get(page.number)
        if scan and _has_pasted_picture(page):
            for grid in find_tables_in_pictures(scan.content, page.picture_boxes):
                add_doubts_of_scan(grid, scan.content)
                grids.append(grid)
    return grids


def _has_pasted_picture(page: TextPage) -> bool:
    return bool(page.picture_boxes) and not page.has_hidden_text
