"""PDFs as they are in real life: documents without tables, untidy tables, and scans."""

import pytest

from datalyst.pdf.drafts.draft_table import DraftTable, draft_tables
from datalyst.pdf.page_content import Grid, PageContent
from datalyst.pdf.reader import read_pdf
from datalyst.pdf.scan_doubts import add_doubts_of_scan, add_doubts_of_second_reading
from tests import pdf_samples as samples

SENTENCE = (
    "Revenue grew by 12% to $4.2 million in 2025, while costs fell to $1.1 million."
)


@pytest.fixture
def read(tmp_path):
    def run(content: bytes) -> list[DraftTable]:
        path = tmp_path / "upload.pdf"
        path.write_bytes(content)
        return read_pdf(path, "report.pdf").tables

    return run


# --- Documents without tables -------------------------------------------------


def _pairs(rows, second=100):
    texts = []
    for i, (first, rest) in enumerate(rows):
        texts += [(72, 80 + i * 15, first), (second, 80 + i * 15, rest)]
    return texts


@pytest.mark.parametrize(
    "page",
    [
        samples.lines_of([SENTENCE] * 30),
        _pairs([(f"{i}.", SENTENCE) for i in range(1, 12)]),
        _pairs([("•", f"Shops: {i * 7}, up {i}%") for i in range(1, 12)]),
        _pairs([(f"{i}.", f"Clause {i}") for i in range(1, 12)]),
        _pairs([(f"{i}.1 Part {i}", str(i * 4)) for i in range(1, 12)], second=500),
        _pairs([(f"--flag-{i}", SENTENCE) for i in range(12)], second=160),
    ],
    ids=["numbers in text", "clauses", "bullets", "headings", "contents", "terms"],
)
def test_no_table_is_made_up(read, page):
    assert read(samples.written(page)) == []


def test_an_article_in_columns_is_no_table(read):
    left = samples.lines_of([SENTENCE[:46]] * 30, x=60)
    right = samples.lines_of([SENTENCE[20:66]] * 30, x=320)
    assert read(samples.written(left + right)) == []


# --- Untidy tables --------------------------------------------------------------


def _rows(rows, top=80, step=16, columns=(72, 300, 400)):
    texts = []
    for i, row in enumerate(rows):
        texts.append((columns[0], top + i * step, row[0]))
        texts += [
            (x, top + i * step, value, "r")
            for x, value in zip(columns[1:], row[1:], strict=True)
            if value
        ]
    return texts


PARTS = [[f"Part {i}", f"{i * 3}", f"{i * 7.35:,.2f}"] for i in range(1, 92)]


@pytest.mark.parametrize("repeat", [True, False])
def test_what_every_page_repeats_is_no_part_of_the_table(read, repeat):
    names = ["Name", "Stock", "Price"]
    pages = [
        _rows([names, *PARTS[:45]], top=60),
        _rows([*([names] if repeat else []), *PARTS[45:90]], top=60),
        _rows(PARTS[90:], top=60),  # one row, alone on the last page
    ]
    [table] = read(samples.written(*pages, header="Acme Ltd - Stock"))
    assert table.columns == ["name", "stock", "price"]
    assert table.rows == PARTS
    assert table.pages == [1, 2, 3]


@pytest.mark.parametrize("x", [72, 280], ids=["left", "over a column"])
@pytest.mark.parametrize("repeat", [True, False])
def test_a_heading_close_to_the_rows_is_no_row_on_the_next_pages(read, repeat, x):
    names = ["Name", "Stock", "Price"]
    pages = [
        [(x, 66, "Stock list"), *_rows([*header, *PARTS[start : start + 15]])]
        for start, header in ((0, [names]), (15, [names] if repeat else []))
    ]
    [table] = read(samples.written(*pages))
    assert table.columns == ["name", "stock", "price"]
    assert table.rows == PARTS[:30]


def test_the_name_of_a_group_at_the_top_of_a_page_stays_a_row(read):
    pages = [
        [(72, 66, "Stock list"), *_rows([["Name", "Stock", "Price"], *PARTS[:15]])],
        _rows([["Spare parts", "", ""], *PARTS[15:30]]),
    ]
    [table] = read(samples.written(*pages))
    assert table.rows == [*PARTS[:15], ["Spare parts", "", ""], *PARTS[15:30]]


def test_a_row_that_ends_in_a_raised_digit_is_read(read):
    rows = [["Plot", "Size"], *([f"Plot {i}", f"{i}40 m ²"] for i in range(1, 5))]
    [table] = read(samples.written(_rows(rows, columns=(72, 300))))
    assert table.rows == rows[1:]


def test_text_on_several_lines_stays_in_its_row(read):
    texts = [(72, 80, "Date"), (150, 80, "Details"), (400, 80, "Out", "r")]
    for i, y in enumerate(range(100, 220, 30), 1):
        texts += [
            (72, y, f"0{i} Mar"),
            (150, y, "CARD PAYMENT TO"),
            (150, y + 11, f"SHOP {i}"),
            (400, y, f"{i}5.20", "r"),
        ]
    [table] = read(samples.written(texts))
    assert table.rows == [
        [f"0{i} Mar", f"CARD PAYMENT TO SHOP {i}", f"{i}5.20"] for i in range(1, 5)
    ]


def test_columns_can_be_very_close(read):
    """As a spreadsheet prints them: only a missing space tells them apart."""
    texts = []
    for i in range(12):
        row = ["Invoice", "Customer", "Date"]
        if i:
            row = [f"INV-{i:04}", f"Customer {i:02}", f"{i:02}/03/2026"]
        texts += [
            (x, 80 + i * 13, text) for x, text in zip((72, 113, 169), row, strict=True)
        ]
    [table] = read(samples.written(texts))
    assert table.columns == ["invoice", "customer", "date"]
    assert table.rows[-1] == ["INV-0011", "Customer 11", "11/03/2026"]


def test_words_across_the_page_and_typed_fields(read):
    [table] = read(samples.watermarked())
    assert table.columns == ["item", "units"] and len(table.rows) == 9
    [form] = read(
        samples.typed_form({"Name:": "Jane Doe", "City:": "Pune", "Tax:": "9"})
    )
    assert form.rows == [["Name", "Jane Doe"], ["City", "Pune"], ["Tax", "9"]]


def test_tables_side_by_side_are_two(read):
    left = [["Item", "Amount"], ["Pay", "3,000"], ["Bonus", "500"], ["Total", "3,500"]]
    right = [["Item", "Amount"], ["Tax", "540"], ["Pension", "150"], ["Total", "690"]]
    page = _rows(left, columns=(72, 220)) + _rows(right, columns=(320, 470))
    first, second = read(samples.written(page))
    assert (first.rows, second.rows) == (left[1:], right[1:])


def test_a_form_is_read_as_fields(read):
    rows = [("Full name:", "Jane Doe"), ("City:", "Pune"), ("Income:", "42,000")]
    [table] = read(samples.written(_pairs(rows, second=250)))
    assert table.columns == ["field", "value"]
    assert table.rows[2] == ["Income", "42,000"]


# --- Scans ----------------------------------------------------------------------


@pytest.mark.parametrize("turn", [0, 1.5, 10, -15, 90, 180, 270])
def test_a_crooked_scan(tmp_path, turn):
    path = tmp_path / "scan.pdf"
    path.write_bytes(samples.tilted(samples.drawn(), turn))
    found = read_pdf(path, "scan.pdf")
    [table] = found.tables
    assert table.columns == ["region", "units", "revenue"]
    assert table.rows == [
        ["North", "1,200", "$45,300.50"],
        ["South", "950", "$38,100.00"],
        ["East", "1,430", "-$2,250.75"],
    ]
    # Turned back by as much as it was turned: this way round is clockwise.
    assert found.turns == ({1: turn} if turn in (90, 180, 270) else {})


@pytest.mark.parametrize("how", ["curled", "speckled", "thin", "blurred"])
@pytest.mark.parametrize("lines", [True, False])
def test_poor_scans_keep_every_row_together(read, how, lines):
    pdf, rows = samples.ledger(lines=lines)
    [table] = read(samples.damaged(pdf, how))
    assert table.columns == ["account", "name", "opening", "debit", "closing"]
    assert [[v.replace(",", "") for v in row] for row in table.rows] == [
        [v.replace(",", "") for v in row] for row in rows
    ]


def test_a_flat_picture_is_not_moved():
    np = pytest.importorskip("numpy")
    from datalyst.pdf.scan.page_leveler import PageLeveler
    from datalyst.pdf.scan.recognized_text import RecognizedText

    page = np.full((900, 700, 3), 255, np.uint8)
    page[[20, 450, 880]] = 0
    page[:, [20, 350, 680]] = 0
    corners = [[100, 100], [200, 100], [200, 120], [100, 120]]
    leveler = PageLeveler([RecognizedText("Total", 1.0, corners)], page)
    # The lines have to stay beside their words, at the sides of the page as well.
    assert (leveler.level_image(page[:, :, 0]) == page[:, :, 0]).all()


@pytest.mark.parametrize("back", [True, False])
def test_text_from_the_back_of_the_page_is_left_out(tmp_path, back):
    from PIL import Image, ImageChops, ImageOps

    pdf, rows = samples.ledger(lines=False)
    page = samples.picture_of(pdf, scale=200 / 72).convert("L")
    pale = page.point(lambda v: 255 - (255 - v) // 5)
    if back:  # between the rows, and mirrored
        page = ImageChops.darker(page, ImageChops.offset(ImageOps.mirror(pale), 0, 20))
    else:  # printed that way
        half = page.height // 5
        page.paste(pale.crop((0, half, *page.size)), (0, half))
    assert isinstance(page, Image.Image)
    page.save(tmp_path / "scan.pdf", "PDF", resolution=200)
    [table] = read_pdf(tmp_path / "scan.pdf", "scan.pdf").tables
    assert table.rows == rows


def test_a_watermark_does_not_bend_the_page(tmp_path):
    from PIL import Image, ImageChops, ImageDraw, ImageFont

    pdf, rows = samples.ledger(lines=False)
    page = samples.picture_of(pdf, scale=200 / 72).convert("L")
    mark = Image.new("L", page.size, 255)
    write = ImageDraw.Draw(mark)
    write.text((250, 550), "DRAFT COPY", fill=215, font=ImageFont.load_default(190))
    mark = mark.rotate(35, center=(800, 650), fillcolor=255)
    page = ImageChops.darker(page, mark)
    page.save(tmp_path / "scan.pdf", "PDF", resolution=200)
    [table] = read_pdf(tmp_path / "scan.pdf", "scan.pdf").tables
    assert [r[0] for r in table.rows if r[0]] == [r[0] for r in rows]


def on_a_scan(text, x, top, height=8.0):
    place = {"x0": x, "x1": x + 5.0 * len(text), "top": top, "bottom": top + height}
    return {**place, "text": text, "text_id": f"{text}{top}"}


def test_a_word_a_little_lower_is_still_in_its_row():
    from datalyst.pdf.layout.text_lines import group_into_lines

    words = [
        on_a_scan(text, x, 14.0 * row + low)
        for row in range(4)
        for text, x, low in (("Rent", 10, 0), ("1,250", 200, 3.2), ("980", 300, 3.4))
    ]
    assert [len(line.cells) for line in group_into_lines(words)] == [3] * 4


def test_a_value_beside_two_lines_is_not_taken_for_the_first():
    from datalyst.pdf.layout.text_lines import group_into_lines

    words = [
        on_a_scan("north cable office", 100, 0),
        on_a_scan("6,719", 300, 4.0),
        on_a_scan("board audit legal", 100, 9.6),
    ]
    assert len(group_into_lines(words)[0].cells) == 1


def test_only_a_table_with_lines_between_its_rows_is_closed():
    pytest.importorskip("cv2")
    from datalyst.pdf.scan.line_repair import missing_outer_lines
    from datalyst.pdf.scan.ruled_line import horizontal_line, vertical_line

    columns = [vertical_line(x, 80, 500) for x in (50, 150, 250, 350)]
    rows = [horizontal_line(50, 350, y) for y in range(100, 481, 20)]
    assert [line["top"] for line in missing_outer_lines(rows, columns)] == [80, 500]
    # Too faint to be seen all the way across: they don't show what a cell is.
    pieces = [horizontal_line(150, 250, line["top"]) for line in rows]
    assert missing_outer_lines(pieces, columns) == []
    # Only a line under the names: the texts say where the rows are.
    assert missing_outer_lines([horizontal_line(50, 350, 100)], columns) == []


def test_a_box_around_the_names_is_not_the_whole_table():
    pytest.importorskip("cv2")
    from datalyst.pdf.scan.ruled_line import vertical_line
    from datalyst.pdf.scan.tables_from_lines import is_only_the_header

    names = (50, 80, 350, 100)
    long = [vertical_line(x, 80, 500) for x in (50, 150, 250, 350)]
    short = [vertical_line(x, 80, 101) for x in (50, 150, 250, 350)]
    assert is_only_the_header(names, long)
    assert not is_only_the_header(names, short)
    assert not is_only_the_header((50, 80, 350, 500), long)


def test_a_column_that_is_empty_on_the_last_page_stays():
    first = [["Shop", "Value", "Note"], *([f"A{i}", f"{i}.5", "x"] for i in range(9))]
    last = [["B", "2.5", ""], ["C", "3.5", ""]]
    ranges = [(0.0, 50.0), (60.0, 90.0), (100.0, 150.0)]
    grids = [
        Grid(
            1,
            first,
            [[None] * 3 for _ in first],
            0,
            700,
            is_scanned=True,
            column_ranges=ranges,
        ),
        Grid(
            2,
            last,
            [[None] * 3 for _ in last],
            0,
            99,
            is_scanned=True,
            column_ranges=ranges,
            continues_previous_page=True,
        ),
    ]
    [table] = draft_tables(grids, "x.pdf")
    assert table.columns == ["shop", "value", "note"]
    assert table.rows[-1] == ["C", "3.5", ""]


def test_a_long_receipt_is_read_in_parts(tmp_path):
    from PIL import Image, ImageDraw, ImageFont

    pytest.importorskip("rapidocr")
    rows = [[f"Item {i}", f"{i * 37 + 100}.50"] for i in range(1, 120)]
    page = Image.new("L", (560, 50 * len(rows) + 120), 255)
    write, font = ImageDraw.Draw(page), ImageFont.load_default(26)
    for i, (name, price) in enumerate([["Article", "Price"], *rows]):
        write.text((40, 30 + i * 50), name, font=font, fill=0)
        write.text((520, 30 + i * 50), price, font=font, fill=0, anchor="ra")
    page.save(tmp_path / "receipt.pdf", "PDF", resolution=200)
    [table] = read_pdf(tmp_path / "receipt.pdf", "receipt.pdf").tables
    assert table.columns == ["article", "price"]
    assert table.rows == rows


def test_a_page_of_single_digits_is_read(tmp_path):
    from PIL import Image, ImageDraw, ImageFont

    pytest.importorskip("rapidocr")
    page = Image.new("L", (1650, 1200), 255)
    write, font = ImageDraw.Draw(page), ImageFont.load_default(34)
    for i in range(48):
        write.text((150 + i % 8 * 170, 200 + i // 8 * 130), str(i % 9), font=font)
    page.save(tmp_path / "digits.pdf", "PDF", resolution=200)
    read_pdf(tmp_path / "digits.pdf", "digits.pdf")  # was said to be damaged


def test_pale_digits_that_were_printed_stay():
    np = pytest.importorskip("numpy")
    from datalyst.pdf.scan.confidence import CONFIDENT_WORD_SCORE
    from datalyst.pdf.scan.recognized_text import RecognizedText
    from datalyst.pdf.scan.show_through import separate_show_through

    page, found = np.full((400, 400, 3), 255, np.uint8), []
    texts = [("Rent", 0.99)] * 10 + [("0", 0.85), ("8", 0.99), ("tibérO", 0.7)]
    for i, (text, score) in enumerate(texts):
        page[i * 20 + 5 : i * 20 + 15, 100:200] = 0 if i < 10 else 210
        box = [[90, i * 20], [210, i * 20], [210, i * 20 + 19], [90, i * 20 + 19]]
        found.append(RecognizedText(text, score, box))
    digits = found[:12]
    assert separate_show_through(digits, page, lambda crop: 0.98) == (digits, [])
    # Beside a text from the back, they are kept, but shown as hard to read.
    printed, show_through = separate_show_through(found, page, lambda crop: 1.0)
    assert "tibérO" in [text.text for text in show_through]
    [eight] = [text for text in printed if text.text == "8"]
    assert eight.score < CONFIDENT_WORD_SCORE


@pytest.mark.parametrize(
    "value", ["192.168.100.10", "100-250.00", "Host 10.200.300.40 moved", "0.125.50"]
)
def test_what_may_not_be_an_amount_is_not_put_right(value):
    cells = [["Shop", "Value"], ["A", "1,200.50"], ["B", "2,300.75"], ["C", "9,100.25"]]
    cells.append(["D", value])
    nothing = [[None] * 2 for _ in cells]
    [scan] = draft_tables([Grid(1, cells, nothing, 0, 0, is_scanned=True)], "x.pdf")
    assert scan.rows[-1][1] == value


def drawn_page(size, places, font=32, paper=255):
    """A picture of texts at their places: (x, y, text)."""
    from PIL import Image, ImageDraw, ImageFont

    page = Image.new("L", size, paper)
    write, letters = ImageDraw.Draw(page), ImageFont.load_default(font)
    for x, y, text in places:
        write.text((x, y), text, font=letters, fill=0)
    return page


def test_a_flat_wide_page_is_not_flattened(tmp_path):
    pytest.importorskip("rapidocr")
    about = "for the delivery of copper wire and steel bolts to the northern warehouse"
    rows = [
        [f"{r * 100 + 1000}", f"Payment{r} {about}", f"{r * 91 + 300}.25"]
        for r in range(14)
    ]
    places = [
        (x, 40 + r * 65, text)
        for r, row in enumerate(rows)
        for x, text in zip((60, 1400, 3600), row, strict=True)
    ]
    page = drawn_page((4400, 1000), places)
    page.save(tmp_path / "wide.pdf", "PDF", resolution=200)
    [table] = read_pdf(tmp_path / "wide.pdf", "wide.pdf").tables
    assert [[r[0], r[2]] for r in table.rows] == [[r[0], r[2]] for r in rows]


def test_the_dots_of_a_printed_picture_are_not_taken_for_speckle(tmp_path):
    pytest.importorskip("rapidocr")
    rows = [[f"Item {r}", f"{r * 137 + 1037}.50"] for r in range(12)]
    places = [
        (x, 100 + r * 90, text)
        for r, row in enumerate(rows)
        for x, text in zip((150, 900), row, strict=True)
    ]
    page = drawn_page((1500, 1300), places, font=46, paper=110).convert("1")
    page.convert("L").save(tmp_path / "dots.pdf", "PDF", resolution=300)
    [table] = read_pdf(tmp_path / "dots.pdf", "dots.pdf").tables
    assert [r[-1] for r in table.rows] == [r[-1] for r in rows]


def test_what_is_left_out_is_named():
    grid = Grid(1, [["Shop", "Value"]], [[None] * 2], 0, 0)
    page = PageContent(1, 100, 100, [], show_through_texts=["tibérO", "bisq"])
    add_doubts_of_scan(grid, page)
    assert 'Left out "tibérO", "bisq"' in grid.doubts[-1]


def test_a_very_long_strip_does_not_stop_the_reading(tmp_path):
    Image = pytest.importorskip("PIL.Image")
    pytest.importorskip("rapidocr")
    strip = Image.new("L", (120, 30000), 255)
    strip.save(tmp_path / "blank.pdf", "PDF", resolution=200)
    blank = read_pdf(tmp_path / "blank.pdf", "blank.pdf")
    assert blank.tables == [] and blank.notes == []
    strip.paste(0, (20, 1000, 40, 1010))  # hardly anything, but not nothing
    strip.save(tmp_path / "strip.pdf", "PDF", resolution=200)
    # What can't be read is said, not left out in silence.
    assert "Page 1" in str(read_pdf(tmp_path / "strip.pdf", "strip.pdf").notes)


def test_digits_under_each_other_are_not_a_line(read):
    pdf, rows = samples.ledger(size=6.8, rows=40)
    [table] = read(samples.damaged(pdf, "blurred"))
    assert len(table.columns) == 5 and len(table.rows) == len(rows)


def test_a_table_pasted_as_a_picture(read):
    [table] = read(samples.with_picture(samples.drawn()))
    assert table.scanned and table.rows[1] == ["South", "950", "$38,100.00"]


def test_letters_hidden_behind_a_scan_are_not_trusted(read):
    """Another program put them there, and they are often out of place."""
    [table] = read(samples.recognised())
    assert table.scanned and table.columns == ["region", "units", "revenue"]


def test_the_empty_back_of_a_sheet_is_nothing_to_note(tmp_path):
    path = tmp_path / "scan.pdf"
    path.write_bytes(samples.scanned(samples.drawn(), samples.written([])))
    found = read_pdf(path, "scan.pdf")
    assert len(found.tables) == 1 and found.notes == []


def _scanned(*rows):
    cells = [["Shop", "Value"], *([f"shop {i}", v] for i, v in enumerate(rows))]
    nothing = [[None, None] for _ in cells]
    [table] = draft_tables([Grid(1, cells, nothing, 0, 0, is_scanned=True)], "x.pdf")
    return table


@pytest.mark.parametrize(
    ("values", "odd", "why"),
    [
        (("12.5%", "35.78", "7.1%", "9.9%"), '"35.78"', "lost a % sign"),
        (("$12.50", "547.10", "$7.10", "$9.90"), '"547.10"', "lost a currency sign"),
        (("1,200", "2.886", "3,100", "4,000"), '"2.886"', "a comma may belong"),
    ],
)
def test_misread_signs_are_pointed_out(values, odd, why):
    table = _scanned(*values)
    assert [row[1] for row in table.rows] == list(values)  # nothing is guessed
    assert any(odd in doubt and why in doubt for doubt in table.doubts)


def test_an_s_before_an_amount_is_a_dollar():
    assert _scanned("$12.50", "S47.10", "$7.10").rows[1][1] == "$47.10"


US = ("1,200.50", "33,100.00", "7,450.25")


@pytest.mark.parametrize(
    ("values", "read"),
    [
        ((*US, "91.653.20"), "91,653.20"),
        ((*US, "$1,493,87"), "$1,493.87"),
        ((*US, "(65-340.80)"), "-65,340.80"),
        (("1.200,50", "33.100,00", "7.450,25", "64.319.75"), "64.319,75"),
        # Both ways are used, or too few amounts to tell: left as it is.
        ((*US, "1.200,50", "91.653.20"), "91.653.20"),
        (("1,200.50", "91.653.20"), "91.653.20"),
        # A version, a phone number or a date is no amount.
        ((*US, "91.65.20"), "91.65.20"),
    ],
)
def test_a_misread_comma_is_put_right_when_there_is_no_doubt(values, read):
    table = _scanned(*values)
    assert table.rows[-1][1] == read
    changed = read.strip("$-") != values[-1].strip("$()")
    assert any("like the rest" in d for d in table.doubts) == changed


def test_a_column_a_scan_made_up_is_left_out():
    cells = [["Shop", "", "Value", "Note"], ["A", "", "1.5", ""], ["B", "", "2", ""]]
    nothing = [[None] * 4 for _ in cells]
    [scan] = draft_tables([Grid(1, cells, nothing, 0, 0, is_scanned=True)], "x.pdf")
    assert scan.columns == ["shop", "value", "note"]  # a named one stays
    assert scan.rows == [["A", "1.5", ""], ["B", "2", ""]]


def test_a_lost_decimal_point_is_pointed_out():
    table = _scanned("4.196", "8.463", "2.499", "1.759", "15.905", "4196")
    assert table.rows[-1][1] == "4196"  # nothing is guessed
    assert any('"4196"' in d and "decimal point" in d for d in table.doubts)
    whole = _scanned("1,200", "3,100", "4,000", "2,500", "9,900", "120", "4000")
    assert not any("decimal point" in d for d in whole.doubts)


def test_numbers_the_model_made_up_are_pointed_out():
    grid = Grid(1, [["A", "1,200"], ["B", "77"]], [[None, None]] * 2, 0, 0)
    word = {"x0": 0, "x1": 9, "top": 0, "bottom": 9, "score": 1.0}
    seen = PageContent(1, 100, 100, [{**word, "text": "1,200"}, {**word, "text": "B"}])
    add_doubts_of_second_reading(grid, seen)
    [doubt] = grid.doubts
    assert '"77"' in doubt and "1,200" not in doubt
