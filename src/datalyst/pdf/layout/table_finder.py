from collections.abc import Sequence
from math import inf

from datalyst.pdf.geometry import is_word_inside, middle_of
from datalyst.pdf.layout.aligned_tables import (
    find_aligned_tables,
    find_continued_table,
)
from datalyst.pdf.layout.article_columns import split_article_columns
from datalyst.pdf.layout.headings import find_amount_unit, find_title
from datalyst.pdf.layout.located_grid import LocatedGrid
from datalyst.pdf.layout.missing_rows import report_missing_rows
from datalyst.pdf.layout.repeated_lines import find_page_bodies
from datalyst.pdf.layout.side_by_side import split_side_by_side
from datalyst.pdf.layout.text_lines import TextLine, group_into_lines
from datalyst.pdf.page_content import Grid, PageContent, Word

MOST_SHIFT = 5
RECENT_GRIDS = 3
WHOLE_PAGE = (-inf, inf)


def find_tables(pages: Sequence[PageContent]) -> list[Grid]:
    """The tables on the pages, from top to bottom."""
    found: list[Grid] = []
    last_grid: Grid | None = None
    for page, body in zip(pages, find_page_bodies(pages), strict=True):
        if last_grid and last_grid.page != page.number - 1:
            last_grid = None
        grids = find_page_tables(page, body, last_grid)
        may_hold_rows = [*grids, *([last_grid] if last_grid else [])]
        report_missing_rows(page, may_hold_rows, found[-RECENT_GRIDS:])
        last_grid = grids[-1] if grids else None
        found += grids
    return found


def find_page_tables(
    page: PageContent,
    body: tuple[float, float] = WHOLE_PAGE,
    last_grid: Grid | None = None,
) -> list[Grid]:
    """``last_grid`` is the last table of the page before, which may continue here."""
    top, bottom = body
    words = [word for word in page.words if top <= middle_of(word)[1] <= bottom]
    ruled_tables = _ruled_tables(page, group_into_lines(words), last_grid)
    tables = [
        *(LocatedGrid(grid, box[1]) for grid, box in ruled_tables),
        *_tables_without_lines(page, _words_outside(ruled_tables, words), last_grid),
    ]
    tables.sort(key=lambda table: table.top)
    grids = [grid for table in tables for grid in split_side_by_side(table.grid)]
    for grid in grids:
        grid.is_first_on_page = grid is grids[0]
        grid.is_last_on_page = grid is grids[-1]
    return grids


def _ruled_tables(
    page: PageContent, lines: Sequence[TextLine], last_grid: Grid | None
) -> list[tuple[Grid, tuple]]:
    tables = []
    for grid, box in zip(page.ruled_grids, page.ruled_boxes, strict=True):
        top = box[1]
        grid.continues_previous_page = last_grid is not None and (
            _may_continue(last_grid, grid)
        )
        has_text_above = bool(lines) and lines[0].bottom < top
        is_rest_of_table = grid.continues_previous_page and not has_text_above
        if grid.is_too_small and not is_rest_of_table:
            continue
        grid.title = find_title(lines, top)
        grid.amount_unit = find_amount_unit(lines, top)
        tables.append((grid, box))
    return tables


def _may_continue(last_grid: Grid, grid: Grid) -> bool:
    """Only tables found by their lines go on in another one: they have no ``column_ranges``."""
    return (
        not last_grid.column_ranges
        and len(last_grid.cells[0]) == len(grid.cells[0])
        and abs(last_grid.left - grid.left) < MOST_SHIFT
        and abs(last_grid.right - grid.right) < MOST_SHIFT
    )


def _words_outside(
    tables: Sequence[tuple[Grid, tuple]], words: Sequence[Word]
) -> list[Word]:
    return [
        word
        for word in words
        if not any(is_word_inside(word, box) for _, box in tables)
    ]


def _tables_without_lines(
    page: PageContent, words: Sequence[Word], last_grid: Grid | None
) -> list[LocatedGrid]:
    tables: list[LocatedGrid] = []
    for lines in split_article_columns(group_into_lines(words)):
        if last_grid and last_grid.column_ranges:
            continued, lines = find_continued_table(
                lines, last_grid.column_ranges, page
            )
            tables += continued
        tables += find_aligned_tables(lines, page)
    return tables
