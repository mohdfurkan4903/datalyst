"""The window where the tables of a PDF are checked before they are added."""

import json

import pytest

from tests.unit.test_ui import FakeClient, _chats, _page
from ui.client import ApiError

SALES = {
    "name": "sales",
    "title": "Sales",
    "pages": [1],
    "columns": ["shop", "amount"],
    "rows": [["A", "1,200"], ["B", "900"]],
    "about": "Sales. From report.pdf, page 1.",
    "scanned": False,
    "doubts": ["amount: look here"],
}
COSTS = {**SALES, "name": "costs", "pages": [2, 3], "doubts": []}
FOUND = {"page_count": 3, "tables": [SALES, COSTS], "notes": ["Page 4 is scanned"]}
PDF = ("report.pdf", b"%PDF")


def _window(fake, files=(PDF,), result=None):
    def body():
        import streamlit as st

        from ui.views import pdf

        if "begun" not in st.session_state:
            st.session_state.begun = True
            pdf.start(list(files), kind="add", source=5)

        def approved(tables, about):
            st.session_state.approved = (tables, about)
            return result

        def cancelled(about):
            st.session_state.cancelled = about

        pdf.review("add", approved, cancelled)

    return _page(fake, body).run()


def _button(test, label):
    return next(b for b in test.button if b.label.startswith(label))


def _approved(test):
    files, about = test.session_state["approved"]
    return [(n, json.loads(content)["tables"]) for n, content in files], about


def test_what_was_found_is_shown_and_added():
    fake = FakeClient(pdfs__tables=FOUND, pdfs__page=_jpeg())
    test = _window(fake)
    assert not test.exception
    shown = [w.value.replace("\\", "") for w in test.warning]
    assert shown == ["Page 4 is scanned", "amount: look here"]
    _button(test, "Add 2 tables").click().run()
    [(name, tables)], about = _approved(test)
    assert name == "report.pdf.json" and about["source"] == 5
    assert [t["name"] for t in tables] == ["sales", "costs"]
    assert tables[0]["rows"] == SALES["rows"]
    assert tables[0]["about"] == SALES["about"]
    assert "pdf_review" not in test.session_state


def test_changes_stay_when_another_table_is_looked_at():
    test = _window(FakeClient(pdfs__tables=FOUND, pdfs__page=_jpeg()))
    _field(test, "Table name").input("turnover").run()
    _field(test, "Note for").input("In lakhs").run()
    _field(test, "Name of column 2").input("lakhs").run()
    test.selectbox[0].select(1).run()
    test.checkbox[0].uncheck().run()
    test.selectbox[0].select(0).run()
    assert _field(test, "Table name").value == "turnover"
    _button(test, "Add 1 table").click().run()
    [(_, tables)], _ = _approved(test)
    assert [(t["name"], t["about"]) for t in tables] == [("turnover", "In lakhs")]
    assert tables[0]["columns"] == ["shop", "lakhs"]


def test_a_sideways_scan_is_shown_upright():
    found = {**FOUND, "tables": [SALES], "turns": {"1": 270}}
    test = _window(FakeClient(pdfs__tables=found, pdfs__page=_jpeg()))
    [file] = test.session_state["pdf_review"]["files"]
    assert file["turns"] == {1: 3}


def test_a_password_is_asked_for():
    def tables(name, data, password, pages, policy):
        if password != "open":
            raise ApiError(400, "It is protected with a password.")
        assert pages == "2-3"
        return FOUND

    test = _window(FakeClient(pdfs__tables=tables, pdfs__page=_jpeg()))
    assert "protected" in test.error[0].value
    assert not [b for b in test.button if b.label.startswith("Add")]
    _field(test, "Password").input("open")
    _field(test, "Pages").input("2-3")
    _button(test, "Read again").click().run()
    assert not test.error and _button(test, "Add 2 tables")


def test_two_tables_need_two_names():
    test = _window(FakeClient(pdfs__tables=FOUND, pdfs__page=_jpeg()))
    _field(test, "Table name").input("costs").run()
    _button(test, "Add 2").click().run()
    assert "name of its own" in test.error[0].value
    assert "approved" not in test.session_state


def test_an_error_while_adding_keeps_the_window():
    test = _window(FakeClient(pdfs__tables=FOUND, pdfs__page=_jpeg()), result="No room")
    _button(test, "Add 2").click().run()
    assert test.error[0].value == "No room" and "pdf_review" in test.session_state


def test_several_files_come_one_after_the_other():
    fake = FakeClient(pdfs__tables=FOUND, pdfs__page=_jpeg())
    test = _window(fake, files=[PDF, ("second.pdf", b"%PDF")])
    _button(test, "Add 2").click().run()
    test.run()
    assert "approved" not in test.session_state
    _button(test, "Add 2").click().run()
    files, _ = _approved(test)
    assert [name for name, _ in files] == ["report.pdf.json", "second.pdf.json"]


def test_nothing_found_and_cancelled():
    empty = {"page_count": 1, "tables": [], "notes": []}
    test = _window(FakeClient(pdfs__tables=empty))
    assert "No tables were found" in test.info[0].value
    assert not [b for b in test.button if b.label.startswith("Add")]
    _button(test, "Cancel").click().run()
    assert test.session_state["cancelled"]["source"] == 5


@pytest.mark.parametrize("approve", [True, False])
def test_a_pdf_in_a_chat(approve):
    from ui.views.ask import render

    uploads = {"id": 2, "name": "stock", "kind": "files", "status": "ready"}
    table = {"table": "sales", "rows": 2, "columns": ["shop"], "replaced": False}
    fake = _chats(
        pdfs__tables=FOUND,
        pdfs__page=_jpeg(),
        files__attach={"source": uploads, "tables": [table]},
    )

    def body():
        import streamlit as st

        from ui.views.ask.sending import send

        if "begun" not in st.session_state:
            st.session_state.begun = True
            files = [("notes.csv", b"a\n1"), PDF]
            send({"text": "total?", "files": files, "said": None})
        render()

    test = _page(fake, body).run()
    assert not test.exception and not fake.count("files__attach")
    _button(test, "Add 2 tables" if approve else "Cancel").click().run()
    test.run()
    if approve:
        sent = next(args[0] for name, args, _ in fake.calls if name == "files__attach")
        assert [name for name, _ in sent] == ["notes.csv", "report.pdf.json"]
        assert any(
            name == "questions__ask" and "total?" in args
            for name, args, _ in fake.calls
        )
        shown = [m.value.replace("\\", "") for m in test.markdown]
        assert any("notes.csv, report.pdf" in text for text in shown), shown
    else:
        assert not fake.count("files__attach") and not fake.count("questions__ask")
        assert any("total?" in m.value for m in test.markdown)


def test_a_spoken_question_about_a_cancelled_pdf_is_not_lost_without_a_word():
    from ui.views.ask import render

    def body():
        import streamlit as st

        from ui.views.ask.sending import send

        if "begun" not in st.session_state:
            st.session_state.begun = True
            send({"text": None, "files": [PDF], "said": b"wav"})
        render()

    test = _page(_chats(pdfs__tables=FOUND, pdfs__page=_jpeg()), body).run()
    _button(test, "Cancel").click().run()
    test.run()
    assert "spoken question was not sent" in test.error[0].value


def _field(test, label):
    return next(t for t in test.text_input if t.label.startswith(label))


def _jpeg() -> bytes:
    from io import BytesIO

    from PIL import Image

    out = BytesIO()
    Image.new("RGB", (4, 4)).save(out, "JPEG")
    return out.getvalue()
