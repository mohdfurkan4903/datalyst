"""Adding a bucket, changing it, and checking the PDFs in it."""

from tests.unit.test_ui import FakeClient, _page
from ui.client import ApiError

ABOUT = {
    "bucket": "acme",
    "folder": "in/",
    "region": None,
    "endpoint": "https://r2.example",
    "sign_in": "keys",
    "access_key": "AK",
    "fetched_at": None,
    "tables": [
        {"table": "orders", "files": 2, "first": "in/orders-1.csv", "note": ""},
        {
            "table": "staff",
            "files": 1,
            "first": "in/staff.csv",
            "note": "Read as day first.",
        },
    ],
    "pdfs": [
        {"key": "in/old.pdf", "version": "1", "checked": True},
        {"key": "in/new.pdf", "version": "2", "checked": False},
    ],
    "problems": [{"key": "in/bad.csv", "problem": "It is damaged."}],
}


def _form(fake):
    def body():
        import streamlit as st

        from ui.views import s3

        def added(source):
            st.session_state.added = source

        s3.add_form(added)

    return _page(fake, body).run()


def _panel(fake):
    def body():
        from ui.views import s3

        s3.panel({"id": 5, "kind": "s3", "llm_data_policy": "names"})

    return _page(fake, body).run()


def _field(test, label):
    return next(t for t in test.text_input if t.label == label)


def _click(test, label):
    return next(b for b in test.button if b.label == label).click().run()


def test_another_storage_needs_its_endpoint():
    """Without one, the key would be sent to Amazon."""
    fake = FakeClient(s3__create={"id": 5, "name": "lake"})
    test = _form(fake)
    test.radio[0].set_value("Other (Cloudflare R2, MinIO, …)").run()
    _field(test, "Name").input("Lake")
    _field(test, "Bucket").input("acme")
    _click(test, "Connect")
    assert "Enter the endpoint" in test.error[0].value
    assert not [c for c in fake.calls if c[0] == "s3__create"]


def test_a_bucket_is_added():
    fake = FakeClient(s3__create={"id": 5, "name": "lake"})
    test = _form(fake)
    _click(test, "Connect")
    assert "enter the bucket" in test.error[0].value
    _field(test, "Name").input("Lake")
    _field(test, "Bucket").input(" acme ")
    _field(test, "Access key ID").input("AK")
    _field(test, "Secret access key").input("SK")
    _click(test, "Connect")
    assert not test.exception and test.session_state["added"]["id"] == 5
    [sent] = [kwargs for name, _, kwargs in fake.calls if name == "s3__create"]
    assert sent == {
        "name": "Lake",
        "llm_data_policy": "rows",
        "open_to_all": True,
        "bucket": "acme",
        "folder": "",
        "region": None,
        "endpoint": None,
        "sign_in": "keys",
        "access_key": "AK",
        "secret_key": "SK",
    }


def test_the_sign_in_fits_the_storage():
    test = _form(FakeClient())
    ways = next(r for r in test.radio if r.label == "Sign-in")
    assert len(ways.options) == 3
    ways.set_value("server").run()
    assert "Access key ID" not in [t.label for t in test.text_input]
    next(r for r in test.radio if r.label == "Storage").set_value(
        "Other (Cloudflare R2, MinIO, …)"
    ).run()
    assert not test.exception
    ways = next(r for r in test.radio if r.label == "Sign-in")
    assert len(ways.options) == 2 and _field(test, "Endpoint")


def test_a_mistake_keeps_the_form():
    def refuse(**_):
        raise ApiError(400, "There is no bucket called 'acme' there.")

    test = _form(FakeClient(s3__create=refuse))
    _field(test, "Name").input("Lake")
    _field(test, "Bucket").input("acme")
    _click(test, "Connect")
    assert "no bucket" in test.error[0].value
    assert _field(test, "Bucket").value == "acme"


def test_a_bucket_is_shown_and_changed_without_its_secret():
    fake = FakeClient(s3__about=ABOUT, s3__change=ABOUT)
    test = _panel(fake)
    assert not test.exception
    made = list(test.dataframe[0].value["Made from"])
    assert made == ["2 files, such as in/orders-1.csv", "in/staff.csv"]
    assert "1 PDF to check" in test.info[0].value
    assert test.selectbox[0].value == "in/new.pdf"
    _click(test, "Save")
    [sent] = [kwargs for name, _, kwargs in fake.calls if name == "s3__change"]
    assert (sent["endpoint"], sent["secret_key"]) == ("https://r2.example", None)


def test_a_changed_bucket_says_that_its_files_are_on_the_way():
    about = {**ABOUT, "fetched_at": None, "has_earlier_tables": True}
    test = _panel(FakeClient(s3__about=about))
    assert not test.exception
    assert "earlier tables" in test.info[0].value


def test_a_pdf_is_opened_for_checking():
    fake = FakeClient(s3__about=ABOUT, s3__pdf=b"%PDF", pdfs__tables={})
    test = _panel(fake)
    _click(test, "Check tables")
    assert ("s3__pdf", (5, "in/new.pdf"), {}) in fake.calls
    read = next(args for name, args, _ in fake.calls if name == "pdfs__tables")
    assert read[0] == "new.pdf" and read[-1] == "names"


def test_dates_that_could_be_read_two_ways_are_mentioned():
    test = _panel(FakeClient(s3__about=ABOUT))
    assert not test.exception
    [warning] = test.warning
    assert warning.value == "**staff:** Read as day first\\."
