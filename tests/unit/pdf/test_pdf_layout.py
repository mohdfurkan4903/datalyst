from datalyst.pdf.layout.article_columns import split_article_columns
from datalyst.pdf.layout.column_ranges import find_column_ranges, place_in_columns
from datalyst.pdf.layout.headings import find_amount_unit, find_title
from datalyst.pdf.layout.repeated_lines import find_page_bodies
from datalyst.pdf.layout.side_by_side import split_side_by_side
from datalyst.pdf.layout.table_finder import find_tables
from datalyst.pdf.layout.text_lines import group_into_lines
from datalyst.pdf.page_content import Grid, PageContent

LETTER_WIDTH = 5


def _words(top, *texts, height=10):
    """Each text is (x, words)."""
    words = []
    for x, text in texts:
        for part in text.split():
            end = x + LETTER_WIDTH * len(part)
            words.append(
                {"text": part, "x0": x, "x1": end, "top": top, "bottom": top + height}
            )
            x = end + 3
    return words


def _page(number, *lines):
    return PageContent(number, 600, 800, [word for line in lines for word in line])


def _table(top, *rows):
    lines = [
        _words(top + 15 * i, *zip((50, 250, 350), row, strict=True))
        for i, row in enumerate(rows)
    ]
    return [word for line in lines for word in line]


COSTS = [
    ("Item", "May", "June"),
    ("Rent", "1,200", "1,300"),
    ("Power", "300", "310"),
    ("Water", "40", "45"),
    ("Total", "1,540", "1,655"),
]


def test_words_become_values_and_lines():
    [line] = group_into_lines(_words(100, (50, "Total assets"), (250, "1,200")))
    assert [cell.text for cell in line.cells] == ["Total assets", "1,200"]


def test_dots_that_lead_to_a_number_are_dropped():
    [line] = group_into_lines(_words(100, (50, "Rent . . . . . ."), (250, "7")))
    assert [cell.text for cell in line.cells] == ["Rent", "7"]


def test_the_largest_heading_is_the_title():
    lines = group_into_lines(
        [
            *_words(60, (50, "Balance sheet"), height=16),
            *_words(80, (50, "As at 31 March")),
            *_words(94, (50, "(₹ in lakhs)")),
        ]
    )
    assert find_title(lines, table_top=108) == "Balance sheet"
    assert find_amount_unit(lines, table_top=108) == "₹ in lakhs"
    assert find_title(lines, table_top=400) == ""


def test_values_are_placed_in_their_columns():
    lines = group_into_lines(_table(100, *COSTS))
    columns = find_column_ranges(lines)
    assert len(columns) == 3
    cells = [place_in_columns(line, columns)[0] for line in lines]
    assert cells == [list(row) for row in COSTS]


def test_a_table_without_lines_is_found_and_text_is_not():
    text = _words(60, (50, "The costs of the shop rose a little in June this year"))
    [grid] = find_tables([_page(1, text, _table(100, *COSTS))])
    assert grid.cells == [list(row) for row in COSTS]
    assert find_tables([_page(1, text)]) == []


def test_lines_on_every_page_are_not_part_of_the_table():
    pages = [
        _page(
            number,
            _words(20, (50, "Acme report")),
            _table(100, *COSTS),
            _words(780, (300, f"Page {number} of 3")),
        )
        for number in (1, 2, 3)
    ]
    for top, bottom in find_page_bodies(pages):
        assert 30 <= top <= 105 and 170 <= bottom <= 785


def test_tables_side_by_side_are_split():
    cells = [["Shop", "Sales", "Shop", "Sales"], ["Pune", "1", "Goa", "2"]]
    grid = Grid(1, cells, [[None] * 4 for _ in cells], left=0, right=400)
    left, right = split_side_by_side(grid)
    assert left.cells == [["Shop", "Sales"], ["Pune", "1"]]
    assert right.cells == [["Shop", "Sales"], ["Goa", "2"]]
    assert (left.right, right.left) == (200, 200)


def test_columns_of_an_article_are_read_one_after_the_other():
    words = []
    for i in range(10):
        left, right = (
            (50, "the left side goes on here"),
            (330, "the right side as well"),
        )
        words += _words(100 + 14 * i, left, right)
    columns = split_article_columns(group_into_lines(words))
    assert [column[0].text for column in columns] == [
        "the left side goes on here",
        "the right side as well",
    ]
