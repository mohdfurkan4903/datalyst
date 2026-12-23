import re
from collections.abc import Sequence

from datalyst.pdf.drafts.amounts import is_amount
from datalyst.pdf.page_content import Grid, PageContent
from datalyst.pdf.quoting import quoted
from datalyst.pdf.scan.confidence import CONFIDENT_WORD_SCORE

SCANNED = "Read from a scan. Compare the numbers with the page."
HIDDEN_TEXT = (
    "This page is a scan whose text was recognised by another program. "
    "Compare the numbers with the page."
)
MOST_SHOWN = 5
LONGEST_SHOWN = 30


def add_doubts_of_hidden_text(grid: Grid) -> None:
    grid.doubts.append(HIDDEN_TEXT)


def add_doubts_of_scan(grid: Grid, content: PageContent) -> None:
    grid.is_scanned = True
    grid.doubts.insert(0, SCANNED)
    if uncertain := _uncertain_texts_in(grid, content):
        grid.doubts.append(f"Hard to read: {_shown(uncertain)}.")
    if content.show_through_texts:
        grid.doubts.append(
            f"Left out {_shown(content.show_through_texts)}: pale, and seems to show "
            "through from the back of the page. Add it if it belongs there."
        )


def add_doubts_of_second_reading(grid: Grid, content: PageContent) -> None:
    """Points out the numbers of the AI model that this server doesn't find on the page: a
    model can make up a number."""
    digits_on_page = "".join(_digits(word["text"]) + " " for word in content.words)
    not_found = [
        value
        for row in grid.cells
        for value in row
        if is_amount(value) and _digits(value) not in digits_on_page
    ]
    if not_found:
        grid.doubts.append(
            f"Check {quoted(not_found, MOST_SHOWN)}: a second reading of the page did "
            "not find it."
        )


def _uncertain_texts_in(grid: Grid, content: PageContent) -> list[str]:
    words_in_grid = {
        word for row in grid.cells for cell in row for word in cell.split()
    }
    uncertain = dict.fromkeys(
        word["text"] for word in content.words if word["score"] < CONFIDENT_WORD_SCORE
    )
    return [text for text in uncertain if not words_in_grid.isdisjoint(text.split())]


def _digits(text: str) -> str:
    return re.sub(r"\D", "", text)


def _shown(texts: Sequence[str]) -> str:
    return quoted(texts, MOST_SHOWN, LONGEST_SHOWN)
