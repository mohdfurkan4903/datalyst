from types import SimpleNamespace

import pytest

from datalyst.core.exceptions import LLMError
from datalyst.pdf.ai_model.scan_reading import read_scans_with_ai
from datalyst.pdf.layout.ruled_tables import add_ruled_table
from datalyst.pdf.page_content import Grid, PageContent
from datalyst.pdf.page_numbers import pages_are
from datalyst.pdf.quoting import quoted
from datalyst.pdf.scan_doubts import SCANNED, add_doubts_of_scan
from datalyst.pdf.tables_in_pictures import find_tables_in_pictures


def _grid(rows, page=1):
    return Grid(page, rows, [[None] * len(row) for row in rows], left=0, right=100)


def _word(text, score=0.99, x=0, top=0):
    box = {"x0": x, "x1": x + 20, "top": top, "bottom": top + 10}
    return {**box, "text": text, "score": score}


@pytest.mark.parametrize(
    ("numbers", "expected"),
    [
        ([3], "Page 3 is"),
        ([2, 3, 4, 5], "Pages 2-5 are"),
        ([2, 3, 5, 9], "Pages 2-3, 5 and 9 are"),
    ],
)
def test_page_numbers_in_words(numbers, expected):
    assert pages_are(numbers) == expected


def test_quoted_values():
    assert quoted(["1", "1", "2"], most=3) == '"1", "2"'
    assert quoted(["1", "2", "3"], most=2) == '"1", "2" and more'
    assert quoted(["abcdef", "x"], 1, 3, " and others") == '"abc" and others'


def test_words_that_are_hard_to_read_are_named():
    grid = _grid([["Rent", "1,200"], ["Power", "30"]])
    words = [_word("1,200", score=0.5), _word("30"), _word("elsewhere", score=0.1)]
    add_doubts_of_scan(grid, PageContent(1, 100, 100, words))
    assert grid.is_scanned
    assert grid.doubts == [SCANNED, 'Hard to read: "1,200".']


def test_only_tables_inside_pictures_are_used():
    inside, outside = _grid([["A", "B"], ["x", "1"]]), _grid([["C", "D"], ["y", "2"]])
    content = PageContent(
        1,
        600,
        800,
        words=[],
        ruled_grids=[inside, outside],
        ruled_boxes=[(100, 100, 300, 200), (100, 500, 300, 600)],
    )
    grids = find_tables_in_pictures(content, [(90, 90, 310, 210)])
    assert [grid.cells for grid in grids] == [inside.cells]


class _File:
    def page_picture(self, number):
        return b"picture"


def test_a_page_the_model_fails_on_does_not_lose_the_others():
    def read_picture(picture, page):
        if page == 2:
            raise LLMError("busy")
        return [_grid([["A", "B"], ["x", "1"]], page)]

    grids, unread = read_scans_with_ai(_File(), [1, 2, 3], read_picture)
    assert [grid.page for grid in grids] == [1, 3]
    assert unread == [2]


def test_a_drawn_row_keeps_values_whose_words_stand_on_its_edge():
    """What stands in a cell is found letter by letter, so a word can count although
    its middle is outside."""
    word = {"text": "30", "x0": 60, "x1": 70, "top": 38, "bottom": 48}
    page = PageContent(1, 100, 100, [word])
    rows = [_drawn_row(top) for top in (0, 20)]
    table = SimpleNamespace(
        bbox=(0, 0, 100, 40),
        rows=rows,
        cells=[cell for row in rows for cell in row.cells],
    )
    add_ruled_table(page, table, [["Shop", "Sales"], ["Pune", "10\n20\n30"]])
    [grid] = page.ruled_grids
    assert grid.cells == [["Shop", "Sales"], ["Pune", "10 20 30"]]


def _drawn_row(top):
    cells = [(0, top, 50, top + 20), (50, top, 100, top + 20)]
    return SimpleNamespace(bbox=(0, top, 100, top + 20), cells=cells)
