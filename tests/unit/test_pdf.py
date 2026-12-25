"""Reading the tables of a PDF: every kind of PDF, and what is said about doubts."""

import json

import pytest
from langchain_core.messages import AIMessage

from datalyst.connectors.files import FileStore
from datalyst.connectors.files.connector import FilesDataSource
from datalyst.core.exceptions import ConfigurationError, LLMError
from datalyst.pdf import reader, worker_client
from datalyst.pdf.ai_model.picture_reading import READ_BY_AI, read_picture
from datalyst.pdf.drafts.amounts import normalized_amount
from datalyst.pdf.page_numbers import parse_page_range
from datalyst.pdf.reader import page_picture, read_pdf
from datalyst.pdf.scan_doubts import SCANNED
from tests import pdf_samples as samples

STATEMENT_ROWS = [
    ["Current assets:", "", "", ""],
    ["Cash and cash equivalents", "4", "$12,450", "$9,870"],
    [
        "Trade receivables, net of allowance for doubtful accounts",
        "5",
        "8,120",
        "7,340",
    ],
    ["Inventories", "", "3,300", ""],
    ["Total current assets", "", "23,870", "17,210"],
    ["Non-current assets:", "", "", ""],
    ["Property and equipment", "6", "104500", "98,200"],
    ["Accumulated depreciation", "6", "-21,340", "-18,900"],
    ["Total assets", "", "107,030", "96,510"],
]


@pytest.fixture
def read(tmp_path):
    def run(content: bytes, name="report.pdf", **options):
        path = tmp_path / "upload.pdf"
        path.write_bytes(content)
        return read_pdf(path, name, **options)

    return run


def test_a_table_with_lines(read):
    found = read(samples.drawn())
    [table] = found.tables
    assert (found.page_count, found.notes) == (1, [])
    assert (table.name, table.title, table.pages) == ("report", "Sales by region", [1])
    assert table.columns == ["region", "units", "revenue"]
    assert table.rows[0] == ["North", "1,200", "$45,300.50"]
    assert table.rows[2] == ["East", "1,430", "-$2,250.75"]
    assert table.about == "Sales by region. From report.pdf, page 1."
    assert not table.doubts


def test_merged_cells_count_for_all_they_cover(read):
    rows = [
        ["Region", "Sales", ""],
        ["", "2025", "2026"],
        ["North", "10", "12"],
        ["", "11", "13"],
        ["South", "20", "25"],
    ]
    spans = [
        ("SPAN", (1, 0), (2, 0)),
        ("SPAN", (0, 0), (0, 1)),
        ("SPAN", (0, 2), (0, 3)),
    ]
    [table] = read(samples.drawn(rows, spans)).tables
    assert table.columns == ["region", "sales_2025", "sales_2026"]
    assert table.rows == [
        ["North", "10", "12"],
        ["North", "11", "13"],
        ["South", "20", "25"],
    ]


@pytest.mark.parametrize("lines", [True, False])
@pytest.mark.parametrize("repeat", [0, 1])
def test_a_table_over_several_pages_is_one(read, lines, repeat):
    [table] = read(samples.long_table(120, lines=lines, repeat=repeat)).tables
    assert table.pages == [1, 2, 3, 4]
    assert [r[0] for r in table.rows] == [f"INV-{i:04}" for i in range(1, 121)]
    assert table.rows[-1] == ["INV-0120", "Customer 120", "120,000.50"]


@pytest.mark.parametrize("turn", [0, 90, 270])
def test_a_financial_statement_without_lines(read, turn):
    [table] = read(samples.statement(turn)).tables
    assert table.title == "Consolidated balance sheet"
    assert table.columns == ["item", "note", "c_2026", "c_2025"]
    assert table.rows == STATEMENT_ROWS


def test_headings_part_tables_and_units_are_kept(read):
    first, second = read(samples.reports()).tables
    assert first.columns == ["item", "c_2025", "c_2026"]
    assert first.rows == [
        ["Revenue", "1,200", "1,450"],
        ["Margin (%)", "33", "37"],
        ["Costs", "-800", "-910"],
    ]
    assert first.about.endswith("Amounts: € in thousands.")
    assert (second.name, second.columns) == (
        "staff_by_city",
        ["city", "manager", "staff"],
    )
    assert "Amounts" not in second.about


def test_text_in_two_columns_is_no_table(read):
    assert read(samples.two_columns()).tables == []


def test_a_value_that_is_no_number_is_pointed_out(read):
    rows = [["Shop", "Sales"], ["A", "1,200"], ["B", "1,3O4"], ["C", "900"]]
    [table] = read(samples.drawn(rows)).tables
    assert table.doubts == [
        (
            'sales: "1,3O4" can\'t be read as a number. Correct it, or the whole column '
            "is kept as text."
        )
    ]


def test_a_table_without_names_says_so(read):
    rows = [["A", "1,200"], ["B", "1,300"], ["C", "900"]]
    [table] = read(samples.drawn(rows)).tables
    assert table.columns == ["column_1", "column_2"]
    assert table.rows[0] == ["A", "1,200"]
    assert "No column names" in table.doubts[0]


def test_passwords(read):
    locked = samples.drawn(encrypt="open-me")
    with pytest.raises(ConfigurationError, match="protected with a password"):
        read(locked)
    with pytest.raises(ConfigurationError, match="doesn't open") as wrong:
        read(locked, password="secret-guess")
    assert "secret-guess" not in str(wrong.value)
    assert len(read(locked, password="open-me").tables) == 1


def test_pages_can_be_chosen(read):
    [table] = read(samples.long_table(120), pages="2-3").tables
    assert table.pages == [2, 3]
    with pytest.raises(ConfigurationError, match="doesn't have those pages"):
        read(samples.drawn(), pages="7")
    assert parse_page_range(" 3 - 5 ") == (3, 5) and parse_page_range("") == (
        None,
        None,
    )
    for wrong in ("0", "5-2", "x", "1,2"):
        with pytest.raises(ConfigurationError, match="12-40"):
            parse_page_range(wrong)


def test_long_files_are_read_in_parts(read, monkeypatch):
    monkeypatch.setattr(reader, "MOST_PAGES", 2)
    with pytest.raises(ConfigurationError, match="has 4 pages. Choose up to 2"):
        read(samples.long_table(120))
    assert read(samples.long_table(120), pages="1-2").tables


@pytest.mark.parametrize("content", [b"", b"not a pdf", samples.drawn()[:300]])
def test_damaged_files(read, content):
    with pytest.raises(ConfigurationError, match="damaged"):
        read(content)


def test_a_file_that_takes_too_long_is_stopped(read, monkeypatch):
    monkeypatch.setattr(worker_client, "MOST_SECONDS", 0.01)
    with pytest.raises(ConfigurationError, match="took too long"):
        read(samples.drawn())


# --- Scans -------------------------------------------------------------------


def test_scans_are_read_on_this_computer(read):
    found = read(samples.joined(samples.drawn(), samples.scanned(samples.statement())))
    assert [t.pages for t in found.tables] == [[1], [2]]
    scan = found.tables[1]
    assert scan.scanned and SCANNED in scan.doubts
    assert ["Total assets", "", "107,030", "96,510"] in scan.rows
    assert found.notes == []


def test_several_scans_fit_in_the_memory_allowed(read):
    found = read(samples.scanned(*[samples.statement()] * 4))
    assert {t.scanned for t in found.tables} == {True}
    assert sum(
        ["Total assets", "", "107,030", "96,510"] in t.rows for t in found.tables
    )


def test_scans_without_the_reader_are_named(read, monkeypatch):
    monkeypatch.setattr(worker_client, "is_scan_reading_installed", lambda: False)
    found = read(samples.joined(samples.drawn(), samples.scanned(samples.statement())))
    assert [t.pages for t in found.tables] == [[1]]
    assert found.notes[0].startswith("Page 2 is scanned")
    assert "admin" in found.notes[0]


class Model:
    def __init__(self, reply):
        self.reply, self.messages = reply, []

    def invoke(self, messages):
        self.messages += messages
        if isinstance(self.reply, Exception):
            raise self.reply
        return AIMessage(self.reply)


def _reply(*tables):
    return f"```json\n{json.dumps({'tables': list(tables)})}\n```"


def test_the_model_reads_a_picture():
    model = Model(
        _reply(
            {
                "title": "Costs",
                "unit": "(₹ in lakhs)",
                "columns": ["Item", "2026"],
                "rows": [["Rent . . . . .", "(1,200)"], ["Power", 30], ["Total"]],
            }
        )
    )
    [grid] = read_picture(model, b"jpeg", 4)
    assert (grid.page, grid.title, grid.amount_unit) == (4, "Costs", "₹ in lakhs")
    assert grid.cells == [
        ["Item", "2026"],
        ["Rent", "(1,200)"],
        ["Power", "30"],
        ["Total", ""],
    ]
    assert grid.doubts[0] == READ_BY_AI and "1 row had more or fewer" in grid.doubts[1]
    sent = model.messages[0].content
    assert sent[1]["image_url"]["url"].startswith("data:image/jpeg;base64,")


def test_a_missing_name_above_the_labels_moves_nothing():
    rows = [["Assets"], ["Cash", "4", "12"], ["Stock", "", "3"], ["Total", "", "15"]]
    model = Model(_reply({"columns": ["Note", "2026"], "rows": rows}))
    [grid] = read_picture(model, b"jpeg", 1)
    assert grid.cells[:3] == [
        ["", "Note", "2026"],
        ["Assets", "", ""],
        ["Cash", "4", "12"],
    ]


def test_scanned_pages_join_the_others(read):
    def picture(jpeg, page):
        assert jpeg.startswith(b"\xff\xd8")
        table = {"columns": ["A", "B"], "rows": [[f"row {page}", "1,000"]]}
        return read_picture(Model(_reply(table)), jpeg, page)

    scan = samples.scanned(samples.statement(), samples.statement())
    found = read(samples.joined(samples.drawn(), scan), read_picture=picture)
    assert found.notes == []
    assert [t.pages for t in found.tables] == [[1], [2, 3]]
    assert found.tables[1].scanned and READ_BY_AI in found.tables[1].doubts


@pytest.mark.parametrize("reply", [LLMError("no pictures"), "I see a table", "{}"])
def test_a_page_the_model_can_not_read_loses_nothing_else(read, reply):
    def picture(jpeg, page):
        return read_picture(Model(reply), jpeg, page)

    scan = samples.scanned(samples.statement())
    found = read(samples.joined(samples.drawn(), scan), read_picture=picture)
    assert [t.pages for t in found.tables] == [[1], [2]]
    assert SCANNED in found.tables[1].doubts  # read here instead
    assert "could not read it" in found.notes[0]


def test_many_scans_are_read_in_parts(read, monkeypatch):
    monkeypatch.setattr(reader, "MOST_SCANS", 1)
    scan = samples.scanned(samples.statement(), samples.statement())
    with pytest.raises(ConfigurationError, match="2 scanned pages. Choose up to 1"):
        read(scan, read_picture=lambda jpeg, page: [])


def test_the_picture_of_a_sideways_page_is_upright(tmp_path):
    from io import BytesIO

    from PIL import Image

    path = tmp_path / "x.pdf"
    path.write_bytes(samples.statement(90))
    picture = Image.open(BytesIO(page_picture(path, "x.pdf", 1, None)))
    assert picture.width > picture.height


# --- Amounts -----------------------------------------------------------------


@pytest.mark.parametrize(
    ("written", "read_as"),
    [
        ("1,200.50", "1,200.50"),
        ("(1,234)", "-1,234"),
        ("$ (5.20)", "-$5.20"),
        ("1,234-", "-1,234"),
        ("−7", "-7"),
        ("₹1,20,45,000", "₹12045000"),
        ("1 204 377", "1204377"),
        ("1.234,50", "1.234,50"),
        ("(3.4%)", "-3.4%"),
        ("Rs. 500", "500"),
        ("1,3O4", None),
        ("(12", None),
        ("INV-12", None),
        ("2026-01-05", None),
        ("", None),
    ],
)
def test_amounts(written, read_as):
    assert normalized_amount(written) == read_as


# --- What was approved -------------------------------------------------------


@pytest.fixture
def upload(tmp_path):
    store = FileStore.create(tmp_path)

    def run(tables, name="report.pdf.json"):
        path = tmp_path / "upload.json"
        path.write_text(json.dumps(tables), encoding="utf-8")
        return store.add(path, name)

    run.store, run.root = store, tmp_path
    return run


def test_approved_tables_are_added_with_what_is_known(read, upload):
    drafts = [t.as_dict() for t in read(samples.reports()).tables]
    imported = upload({"tables": drafts})
    assert [t.name for t in imported] == ["profit_and_loss", "staff_by_city"]
    source = FilesDataSource(upload.store.url, upload.root)
    try:
        result = source.execute("SELECT sum(c_2026) FROM profit_and_loss")
        assert result.rows == [[1450 + 37 - 910]]
        described = source.describe_tables()
        assert "€ in thousands" in described[0].description
    finally:
        source.close()


def test_a_currency_is_told_to_the_model(upload):
    rows = [["A", "$1,200"], ["B", "$900"]]
    upload({"tables": [{"name": "t", "columns": ["Shop", "Sales"], "rows": rows}]})
    source = FilesDataSource(upload.store.url, upload.root)
    try:
        [table] = source.describe_tables()
        assert [c.description for c in table.columns] == [None, "In $"]
    finally:
        source.close()


def test_the_first_row_is_the_names_even_if_all_is_text(upload):
    rows = [["Asha", 'Head, "sales"'], ["Kari", "=1+1"]]
    [table] = upload(
        {"tables": [{"name": "People!", "columns": ["Name", "Role"], "rows": rows}]}
    )
    assert (table.name, table.rows, table.columns) == ("people", 2, ["name", "role"])


def test_half_an_emoji_does_not_stop_a_checked_table(upload):
    broken = "Oslo \ud83d"
    upload({"tables": [{"name": "t", "columns": ["Shop"], "rows": [[broken]]}]})


@pytest.mark.parametrize(
    ("tables", "message"),
    [
        ({}, "does not hold tables"),
        ([], "does not hold tables"),
        ({"tables": []}, "at least one"),
        ({"tables": [{"name": "a", "columns": ["x"], "rows": [[{}]]}]}, "not hold"),
        ({"tables": [{"name": "a", "columns": ["x"], "rows": [["1", "2"]]}]}, "1 val"),
        ({"tables": [{"name": "a", "columns": ["x"], "rows": [[""]]}]}, "no data"),
        ({"tables": [{"name": "a", "columns": ["x"], "rows": [["1"]]}] * 2}, "Two"),
    ],
)
def test_what_can_not_be_added(upload, tables, message):
    with pytest.raises(ConfigurationError, match=message):
        upload(tables)
    assert upload.store.files() == []


def test_a_pdf_itself_has_to_be_checked_first(tmp_path):
    path = tmp_path / "x.pdf"
    path.write_bytes(samples.drawn())
    with pytest.raises(ConfigurationError, match="have to be checked"):
        FileStore.create(tmp_path).add(path, "x.pdf")
