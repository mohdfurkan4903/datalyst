from datetime import datetime

import httpx
import pytest

from datalyst.connectors.files import FilesDataSource
from datalyst.connectors.sheets import SheetsStore, parse_link
from datalyst.connectors.sheets.links import link_to
from datalyst.core.connection import ConnectionSettings, GoogleSheets, describe
from datalyst.core.exceptions import ConfigurationError
from tests import fake_google
from tests.fake_google import ORDERS, link, sheet_id, workbook

KEY = fake_google.service_account_key()


@pytest.fixture
def google(monkeypatch):
    return fake_google.install(monkeypatch)


@pytest.fixture
def store(tmp_path):
    return SheetsStore.create(tmp_path)


@pytest.fixture
def fetch(store):
    def run(*links, key=None, most=10**7, strict=False):
        sheets = GoogleSheets(sheets=[parse_link(text) for text in links], key=key)
        connection = ConnectionSettings(url=store.url, google_sheets=sheets)
        return store.refresh(connection, most, strict)

    return run


@pytest.fixture
def query(store, tmp_path):
    source = FilesDataSource(store.url, tmp_path)
    yield lambda sql: source.execute(sql).rows
    source.close()


def tables(store):
    return [file.table for file in store.files()]


# --- Links ------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "https://docs.google.com/spreadsheets/d/{}/edit?gid=5#gid=5",
        "https://docs.google.com/spreadsheets/d/{}",
        "  docs.google.com/spreadsheets/d/{}/edit?usp=sharing ",
        "https://docs.google.com/spreadsheets/u/1/d/{}/htmlview",
        "https://docs.google.com/a/acme.com/spreadsheets/d/{}/edit",
        "https://drive.google.com/file/d/{}/view",
        "https://drive.google.com/open?id={}",
    ],
)
def test_links_people_copy(text):
    sheet = parse_link(text.format(sheet_id("a")))
    assert (sheet.id, sheet.published) == (sheet_id("a"), False)
    assert parse_link(link_to(sheet)) == sheet


def test_a_sheet_published_to_the_web():
    url = f"https://docs.google.com/spreadsheets/d/e/{sheet_id('2PACX')}/pubhtml"
    sheet = parse_link(url)
    assert sheet.published and link_to(sheet) == url


@pytest.mark.parametrize(
    "text",
    [
        "",
        "budget",
        "https://example.com/spreadsheets/d/{}/edit",
        "https://docs.google.com.evil.example/spreadsheets/d/{}/edit",
        "https://docs.google.com@evil.example/spreadsheets/d/{}/edit",
        "https://docs.google.com/document/d/{}/edit",
        "https://docs.google.com/spreadsheets/d/../../{}",
        "file:///spreadsheets/d/{}",
        "http://[bad/{}",
    ],
)
def test_what_is_no_link_to_a_sheet(text):
    with pytest.raises(ConfigurationError, match="not a link to a Google Sheet"):
        parse_link(text.format(sheet_id("a")))


# --- What is in the sheets ----------------------------------------------------------


def test_an_untidy_sheet(google, store, fetch, query):
    tabs = {
        "Orders 2026": [
            ["Orders of all shops"],
            [],
            ["Order", "Placed", "Paid", "Share", "Amount", "Note"],
            ["0012", datetime(2026, 3, 1), True, 0.125, 1200.5, "Loading..."],
            ["0013", datetime(2026, 3, 2), False, 0.5, "#N/A", None],
            [None, None, None, None, None, None],
        ],
        "Empty": [],
        "Only names": [["A", "B"]],
        "Secret": ORDERS,
        "ग्राहक": [["नाम", "शहर"], ["आशा", "पुणे"]],
    }
    google.add("Shop", workbook(tabs, hidden=("Secret",)))
    assert fetch(link("Shop")) == []
    assert tables(store) == ["orders_2026", "ग्राहक"]
    assert query(
        "SELECT * EXCLUDE placed, CAST(placed AS VARCHAR) FROM orders_2026"
    ) == [
        ["0012", True, 0.125, 1200.5, None, "2026-03-01"],
        ["0013", False, 0.5, None, None, "2026-03-02"],
    ]


def test_names_stay_when_tabs_come_and_go(google, store, fetch):
    url = google.add("Budget v1.2", workbook({"Sheet1": ORDERS}))
    fetch(url)
    assert tables(store) == ["budget_v1_2"]
    google.add(
        "Budget v1.2", workbook({"Sheet1": ORDERS, "Sheet2": ORDERS, "Q1": ORDERS})
    )
    fetch(url)
    assert tables(store) == ["budget_v1_2", "budget_v1_2_sheet2", "q1"]
    google.add("Budget v1.2", workbook({"Q1": ORDERS}))
    fetch(url)
    assert tables(store) == ["q1"]


def test_two_spreadsheets_with_the_same_tabs(google, store, fetch):
    for name in ("North", "South"):
        google.add(name, workbook({"Orders": ORDERS}))
    for _ in range(2):
        assert fetch(link("North"), link("South")) == []
        assert tables(store) == ["orders", "south_orders"]
    # Its table keeps its name while the other one can't be fetched.
    google.files[sheet_id("North")]["shared"] = False
    google.files[sheet_id("South")]["content"] = workbook({"Orders": ORDERS[:2]})
    [problem] = fetch(link("North"), link("South"))
    assert problem.startswith("North: ") and tables(store) == ["orders", "south_orders"]


def test_only_what_changed_is_replaced(google, store, fetch, query):
    url = google.add("Shop", workbook({"Orders": ORDERS, "Staff": ORDERS}))
    fetch(url)
    before = {f.table: f.updated_at for f in store.files()}
    fetch(url)
    google.files[sheet_id("Shop")]["content"] = workbook(
        {"Orders": [*ORDERS, ["A-3", 5]], "Staff": ORDERS}
    )
    fetch(url)
    after = {f.table: f.updated_at for f in store.files()}
    assert after["staff"] == before["staff"] and after["orders"] > before["orders"]
    assert query("SELECT count(*) FROM orders") == [[3]]


def test_a_sheet_read_by_an_older_datalyst_is_read_again(google, store, fetch, query):
    fetch(google.add("Shop", workbook({"Orders": ORDERS})))
    state = store.state()
    del state[sheet_id("Shop")]["reading"]
    store._write_state(state)
    [table] = store.directory.glob("orders.parquet")
    table.write_bytes(b"as it was read before")
    fetch(link("Shop"))
    assert query("SELECT count(*) FROM orders") == [[2]]


def test_a_lost_table_is_fetched_again(google, store, fetch):
    url = google.add("Shop", workbook({"Orders": ORDERS}))
    fetch(url)
    store.remove("orders")
    fetch(url)
    assert tables(store) == ["orders"]


# --- When it can't be fetched ---------------------------------------------------------


def test_the_last_copy_stays_when_google_fails(google, store, fetch, query):
    url = google.add("Shop", workbook({"Orders": ORDERS}))
    fetch(url)
    for fail in (
        httpx.ConnectError("no network"),
        httpx.ReadTimeout("slow"),
        httpx.Response(503),
        httpx.Response(200, content=b"PK damaged"),
        httpx.Response(200, content=b"%PDF"),
    ):
        google.fail = fail
        [problem] = fetch(url)
        assert problem.startswith("Shop: "), problem
        assert query("SELECT count(*) FROM orders") == [[2]]
        [about] = store.about([parse_link(url)])
        assert about["problem"] and about["tables"] == ["orders"]
    google.fail = None
    assert fetch(url) == [] and store.about([parse_link(url)])[0]["problem"] is None


def test_a_sheet_without_rows_any_more_loses_its_table(google, store, fetch, query):
    url = google.add("Shop", workbook({"Orders": ORDERS}))
    fetch(url)
    google.add("Shop", workbook({"Orders": ORDERS[:1]}))
    assert fetch(url) == ["Shop: 'Shop' has no data rows."]
    assert tables(store) == []
    google.add("Shop", workbook({"Orders": ORDERS}))
    assert fetch(url) == []
    assert query("SELECT count(*) FROM orders") == [[2]]


def test_a_change_that_fails_changes_nothing(google, store, fetch):
    url = google.add("Shop", workbook({"Orders": ORDERS}))
    new = google.add("New", workbook({"Extra": ORDERS}))
    fetch(url)
    state = store.state()
    with pytest.raises(ConfigurationError, match="no Google Sheet at this link"):
        fetch(new, link("gone"), strict=True)
    assert tables(store) == ["orders"] and store.state() == state
    assert not [p for p in store.directory.iterdir() if p.name.startswith(".new")]


def test_a_busy_google_is_asked_again(google, fetch):
    url = google.add("Shop", workbook({"Orders": ORDERS}))
    google.busy = 2
    assert fetch(url) == []


@pytest.mark.parametrize(
    ("about", "why"),
    [
        ({"shared": False}, "not shared by link"),
        ({"download": False}, "turned off downloading"),
        ({"content": workbook({"Empty": []})}, "no data rows"),
    ],
)
def test_why_a_shared_sheet_is_not_read(google, fetch, about, why):
    url = google.add("Shop", workbook({"Orders": ORDERS}))
    google.files[sheet_id("Shop")].update(about)
    [problem] = fetch(url)
    assert why in problem


def test_a_sheet_that_is_too_large(google, fetch):
    [problem] = fetch(google.add("Shop", workbook({"Orders": ORDERS})), most=1000)
    assert "larger than" in problem


def test_a_redirect_out_of_google_is_not_followed(google, fetch):
    url = google.add("Shop", b"")
    google.fail = httpx.Response(302, headers={"location": "http://169.254.169.254/"})
    [problem] = fetch(url)
    assert "not shared" in problem and len(google.asked) == 1


def test_links_are_not_logged(google, fetch, caplog):
    caplog.set_level("DEBUG", logger="httpx")  # the commands make it quieter
    url = google.add("Shop", workbook({"Orders": ORDERS}))
    fetch(url)
    fetch(url, key=KEY)
    assert sheet_id("Shop") not in caplog.text
    # Requests to others still are.
    assert "oauth2.googleapis.com" in caplog.text


# --- Private sheets -------------------------------------------------------------------


def test_a_private_sheet_is_read_with_a_key(google, store, fetch):
    url = google.add("Payroll", workbook({"Staff": ORDERS}), shared=False)
    assert fetch(url, key=KEY) == []
    assert tables(store) == ["staff"]
    hosts = [request.url.host for request in google.asked]
    assert hosts == ["www.googleapis.com", "oauth2.googleapis.com"][::-1] + [
        "www.googleapis.com"
    ]


def test_a_large_private_sheet_and_an_excel_file(google, store, fetch):
    big = google.add("Big", workbook({"Rows": ORDERS}), shared=False, big=True)
    excel = google.add(
        "Old.xlsx", workbook({"Sheet1": ORDERS}), shared=False, type=fake_google.XLSX
    )
    assert fetch(big, excel, key=KEY) == []
    assert tables(store) == ["old", "rows"]


@pytest.mark.parametrize(
    ("about", "why"),
    [
        ({"for_key": False}, f"{fake_google.EMAIL} can't open this sheet"),
        ({"download": False}, "turned off downloading"),
        ({"type": "application/pdf"}, "is not a spreadsheet"),
    ],
)
def test_why_a_private_sheet_is_not_read(google, fetch, about, why):
    url = google.add("Payroll", workbook({"Staff": ORDERS}), shared=False, **about)
    [problem] = fetch(url, key=KEY)
    assert why in problem


def test_problems_with_the_key(google, fetch):
    url = google.add("Payroll", workbook({"Staff": ORDERS}))
    google.api_on = False
    assert "Google Drive API is turned off" in fetch(url, key=KEY)[0]
    google.key_ok = False
    assert "does not accept the key" in fetch(url, key=KEY)[0]
    for key in ("{}", "no json", KEY.replace("PRIVATE KEY", "NOTHING"), "[]"):
        with pytest.raises(ConfigurationError, match="not the key of a Google service"):
            fetch(url, key=key)


def test_the_key_is_never_shown(google, store):
    sheets = GoogleSheets(sheets=[parse_link(link("a"))], key=KEY)
    shown = describe(ConnectionSettings(url=store.url, google_sheets=sheets))
    assert shown["google_sheets"]["has_key"] is True
    assert "PRIVATE" not in str(shown)


def test_sheets_are_no_part_of_a_database():
    with pytest.raises(ValueError, match="not part of a database"):
        ConnectionSettings(
            url="postgresql://x@y/z",
            google_sheets=GoogleSheets(sheets=[parse_link(link("a"))]),
        )


@pytest.mark.parametrize("title", ["A very long title " * 5, "बिक्री रिपोर्ट " * 9])
def test_tabs_of_a_sheet_with_a_long_title(google, store, fetch, title):
    google.add(title, workbook({"Sheet1": ORDERS, "Sheet2": ORDERS, "Sheet3": ORDERS}))
    assert fetch(link(title)) == []
    assert len(tables(store)) == 3


@pytest.mark.parametrize(
    "answer",
    [
        httpx.Response(200, text="not JSON"),
        httpx.Response(200, json=["a list"]),
        httpx.Response(200, json={"no": "token"}),
    ],
)
def test_an_unexpected_answer_from_google(google, fetch, answer):
    google.add("Sales", workbook({"Orders": ORDERS}))
    google.fail = answer
    [problem] = fetch(link("Sales"), key=fake_google.service_account_key())
    assert "unexpected answer" in problem


def test_an_unexpected_answer_about_a_private_sheet(google, fetch, monkeypatch):
    url = google.add("Sales", workbook({"Orders": ORDERS}))
    monkeypatch.setattr(google, "_drive", lambda _: httpx.Response(200, text="oops"))
    [problem] = fetch(url, key=fake_google.service_account_key())
    assert "unexpected answer" in problem


@pytest.mark.parametrize("address", ["https://docs.google.com:99999/x", "https://[x"])
def test_a_redirect_to_no_address(google, fetch, address):
    google.fail = httpx.Response(302, headers={"location": address})
    [problem] = fetch(link("Sales"))
    assert "not shared by link" in problem
