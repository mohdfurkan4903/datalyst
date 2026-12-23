"""PDFs as they are in real life: documents without tables, untidy tables, and scans."""

import pytest

from datalyst.pdf import reader
from datalyst.pdf.drafts import DraftTable, draft_tables
from datalyst.pdf.layout import Grid, Sheet
from datalyst.pdf.reader import read_pdf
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


@pytest.mark.parametrize("turn", [0, 1.5, 90, 180, 270])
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
    [table] = draft_tables([Grid(1, cells, nothing, 0, 0, scanned=True)], "x.pdf")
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


def test_numbers_the_model_made_up_are_pointed_out():
    grid = Grid(1, [["A", "1,200"], ["B", "77"]], [[None, None]] * 2, 0, 0)
    word = {"x0": 0, "x1": 9, "top": 0, "bottom": 9, "score": 1.0}
    seen = Sheet(1, 100, 100, [{**word, "text": "1,200"}, {**word, "text": "B"}])
    reader._compare([grid], 1, seen)
    [doubt] = grid.doubts
    assert '"77"' in doubt and "1,200" not in doubt
