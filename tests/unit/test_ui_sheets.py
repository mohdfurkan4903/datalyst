"""Adding Google Sheets, and changing them."""

from tests.unit.test_ui import FakeClient, _page
from ui.client import ApiError

LINK = "https://docs.google.com/spreadsheets/d/" + "a" * 44 + "/edit"
SHEET = {
    "link": LINK,
    "title": "Shop",
    "tables": ["orders", "staff"],
    "fetched_at": "2026-12-23T10:00:00+00:00",
    "problem": None,
}


def _form(fake):
    def body():
        import streamlit as st

        from ui.views import sheets

        def added(source):
            st.session_state.added = source

        sheets.add_form(added)

    return _page(fake, body).run()


def _panel(fake):
    def body():
        from ui.views import sheets

        sheets.panel({"id": 5, "kind": "google-sheets"})

    return _page(fake, body).run()


def _click(test, label):
    return next(b for b in test.button if b.label == label).click().run()


def test_sheets_shared_by_link_are_added():
    fake = FakeClient(sheets__create={"id": 5, "name": "budget"})
    test = _form(fake)
    _click(test, "Connect")
    assert "Give the source a name" in test.error[0].value
    test.text_input[0].input("Budget").run()
    test.text_area[0].input(f"{LINK}\n\n {LINK}2 ").run()
    _click(test, "Connect")
    assert not test.exception and test.session_state["added"]["id"] == 5
    [(_, args, _)] = [c for c in fake.calls if c[0] == "sheets__create"]
    assert args == ("Budget", [LINK, f"{LINK}2"], None, "rows", True)
    assert test.text_area[0].value == ""  # a new form


def test_a_private_sheet_needs_a_key_and_a_mistake_keeps_the_form():
    def refuse(*_):
        raise ApiError(400, "It is not shared.")

    test = _form(FakeClient(sheets__create=refuse))
    test.text_input[0].input("Budget").run()
    test.text_area[0].input(LINK).run()
    _click(test, "Connect")
    assert "not shared" in test.error[0].value and test.text_area[0].value == LINK
    test.radio[0].set_value("Private").run()
    assert "service account" in " ".join(m.value for m in test.markdown)
    _click(test, "Connect")
    assert "Choose the key file" in test.error[0].value


def test_sheets_are_shown_fetched_and_changed():
    about = {"sheets": [SHEET], "service_account": "reader@x.iam.gserviceaccount.com"}
    fake = FakeClient(sheets__about=about, sheets__refresh=about, sheets__change=about)
    test = _panel(fake)
    assert not test.exception
    assert test.dataframe[0].value["Tables"][0] == "orders, staff"
    _click(test, "Fetch now")
    assert fake.count("sheets__refresh") == 1
    _click(test, "Save")
    test.radio[0].set_value("Anyone with the link").run()
    _click(test, "Save")
    # None keeps the stored key, "" removes it.
    sent = [args for name, args, _ in fake.calls if name == "sheets__change"]
    assert sent == [(5, [LINK], None), (5, [LINK], "")]


def test_an_empty_key_file_does_not_remove_the_stored_key():
    about = {"sheets": [SHEET], "service_account": "reader@x.iam.gserviceaccount.com"}
    fake = FakeClient(sheets__about=about, sheets__change=about)
    test = _panel(fake)
    test.file_uploader[0].upload("key.json", b"", "application/json").run()
    _click(test, "Save")
    assert "key file is empty" in test.error[0].value
    assert not fake.count("sheets__change")
