"""An admin says what the data means, checks what the AI model made of it, and saves."""

import copy

import pytest

from tests.speech_server import recording
from tests.unit.test_ui import SHOP, STOCK, FakeClient, _page
from ui.client import ApiError

SUGGESTED = {
    "descriptions": [
        {"table": None, "column": None, "text": "Our sales", "current": "Old"},
        {"table": "public.orders", "column": None, "text": "Orders", "current": None},
        {"table": "public.orders", "column": "amt", "text": "Euros", "current": None},
    ],
    "terms": [
        {"term": "Revenue", "definition": "Paid", "current": "All", "sql_hint": "S 1"},
        {"term": "Churn", "definition": "Gone", "current": None, "sql_hint": None},
    ],
    "links": [{"child": "public.orders.c", "parent": "public.customers.id"}],
    "not_placed": ["The *warehouse*"],
}
ORDERS = {"schema_name": "public", "name": "orders", "kind": "table", "columns": []}
NOTHING = {"descriptions": [], "terms": [], "links": [], "not_placed": []}


def _fake(voice=True, **more):
    answers = {
        "account__me": {"voice": voice},
        "sources__all": [SHOP, STOCK],
        "catalog__tables": [ORDERS],
        "catalog__suggest": lambda *_: copy.deepcopy(SUGGESTED),
        "catalog__save_suggestions": None,
        **more,
    }
    return FakeClient(**answers)


def _open_page(fake, admin=True, describing=2):
    def body():
        import streamlit as st

        from ui.views.catalog import render, start_describing

        st.session_state.admin = admin
        if not admin:
            st.session_state.user = {"id": 2, "email": "u@x.io", "role": "analyst"}
        if "describing" not in st.session_state and describing:
            start_describing({"id": describing, "name": "stock"})
        render()

    test = _page(fake, body)
    return _run(test)


def _run(test):
    test.run()
    assert not test.exception, test.exception
    return test


def _click(test, label):
    next(b for b in test.button if b.label == label).click()
    return _run(test)


def _labels(test):
    return [b.label for b in test.button]


def _calls(fake, name):
    return [args for called, args, _ in fake.calls if called == name]


def _suggested(fake):
    test = _open_page(fake)
    test.text_area[0].set_value("Orders are sales")
    return _click(test, "Suggest descriptions")


def test_from_the_list_of_tables_to_saved_descriptions():
    fake = _fake()
    test = _open_page(fake, describing=None)
    test.selectbox(key="tables-source").set_value("stock").run()
    _click(test, "Describe by speaking")
    assert test.title[0].value == "Describe stock"
    test.text_area[0].set_value(" Orders are sales ")
    _click(test, "Suggest descriptions")
    assert _calls(fake, "catalog__suggest") == [(2, "Orders are sales")]
    assert not _calls(fake, "catalog__save_suggestions")

    assert test.title[0].value == "Check before saving"
    assert "\\*warehouse\\*" in test.warning[0].value
    captions = [c.value for c in test.caption]
    assert "Now: Old" in captions and "Now: All" in captions
    assert test.code[0].value == "S 1"
    _click(test, "Save 6 entries")
    [(source, descriptions, terms, links)] = _calls(fake, "catalog__save_suggestions")
    assert source == 2
    assert descriptions == [
        {"table": None, "column": None, "text": "Our sales"},
        {"table": "public.orders", "column": None, "text": "Orders"},
        {"table": "public.orders", "column": "amt", "text": "Euros"},
    ]
    assert terms == [
        {"term": "Revenue", "definition": "Paid"},
        {"term": "Churn", "definition": "Gone"},
    ]
    assert links == SUGGESTED["links"]

    # Back at the same source, and what was said is gone.
    assert test.selectbox(key="tables-source").value == "stock"
    _click(test, "Describe by speaking")
    assert test.text_area[0].value == ""


def test_only_what_is_ticked_is_saved_as_corrected():
    fake = _fake()
    test = _suggested(fake)
    test.text_area[0].set_value("All our sales")
    for box in (1, 2, 3, 5):
        test.checkbox[box].uncheck()
    _run(test)
    assert "Save 2 entries" in _labels(test)
    test.text_input[0].set_value("Lost customers").run()
    _click(test, "Save 2 entries")
    [(_, descriptions, terms, links)] = _calls(fake, "catalog__save_suggestions")
    assert [each["text"] for each in descriptions] == ["All our sales"]
    assert terms == [{"term": "Lost customers", "definition": "Gone"}]
    assert links == []


def test_with_nothing_ticked_there_is_nothing_to_save():
    test = _suggested(_fake())
    for box in test.checkbox:
        box.uncheck()
    _run(test)
    assert next(b for b in test.button if b.label == "Save").disabled


def test_mistakes_are_named_and_nothing_is_saved():
    fake = _fake()
    test = _suggested(fake)
    test.text_area[0].set_value("  ")
    _click(test, "Save 6 entries")
    assert "empty" in test.error[0].value
    test.text_area[0].set_value("x")
    test.text_input[0].set_value("revenue")
    _click(test, "Save 6 entries")
    assert test.error[0].value == "Two of the terms have the same name."
    test.text_input[0].set_value("?")
    _click(test, "Save 6 entries")
    assert test.error[0].value == "A term needs a letter or a number."
    assert not _calls(fake, "catalog__save_suggestions")


def test_a_refused_save_keeps_the_corrections():
    def refuse(*_):
        raise ApiError(404, "The table x is gone. Nothing was saved.")

    fake = _fake(catalog__save_suggestions=refuse)
    test = _suggested(fake)
    test.text_area[0].set_value("Corrected")
    _click(test, "Save 6 entries")
    assert "Nothing was saved" in test.error[0].value
    assert test.text_area[0].value == "Corrected"


def test_words_and_corrections_survive_a_visit_to_another_page():
    fake = _fake()
    test = _open_page(fake)
    test.text_area[0].set_value("A long story").run()
    _click(test, "All tables")
    _click(test, "Describe by speaking")
    assert test.title[0].value == "Describe stock"
    assert test.text_area[0].value == "A long story"
    _click(test, "Suggest descriptions")
    test.text_area[0].set_value("Corrected")
    test.checkbox[1].uncheck()
    _run(test)
    _click(test, "All tables")
    _click(test, "Describe by speaking")
    assert test.text_area[0].value == "Corrected"
    assert not test.checkbox[1].value
    _click(test, "Change my words")
    assert test.text_area[0].value == "A long story"
    _click(test, "Suggest descriptions")
    assert test.text_area[0].value == "Our sales" and test.checkbox[1].value


def test_each_source_has_its_own_words():
    fake = _fake()
    test = _open_page(fake)
    test.text_area[0].set_value("About stock").run()
    _click(test, "All tables")
    test.selectbox(key="tables-source").set_value("shop").run()
    _click(test, "Describe by speaking")
    assert (test.title[0].value, test.text_area[0].value) == ("Describe shop", "")


def test_recordings_are_added_to_the_words():
    said = iter(["Orders are sales.", "Amounts are in euros."])
    fake = _fake(questions__transcribe=lambda *_: next(said))
    test = _open_page(fake)
    test.text_area[0].set_value("Typed.").run()
    for _ in range(2):
        test.audio_input[0].set_value(("a.wav", recording(), "audio/wav"))
        _run(test)
        assert test.audio_input[0].value is None  # ready for the next one
    assert test.text_area[0].value == (
        "Typed.\nOrders are sales.\nAmounts are in euros."
    )
    assert [args[0] for args in _calls(fake, "questions__transcribe")] == [2, 2]


def test_a_recording_that_fails_is_not_sent_again_by_itself():
    answers = [ApiError(400, "I didn't hear anything."), "Orders are sales."]

    def transcribe(*_):
        answer = answers.pop(0)
        if isinstance(answer, ApiError):
            raise answer
        return answer

    fake = _fake(questions__transcribe=transcribe)
    test = _open_page(fake)
    test.audio_input[0].set_value(("a.wav", recording(), "audio/wav"))
    _run(test)
    assert "hear anything" in test.error[0].value
    test.text_area[0].set_value("Typed.").run()
    assert len(_calls(fake, "questions__transcribe")) == 1
    _click(test, "Try again")
    assert test.text_area[0].value == "Typed.\nOrders are sales."


def test_without_voice_it_is_typed():
    fake = _fake(voice=False)
    test = _open_page(fake, describing=None)
    _click(test, "Describe in your own words")
    assert not test.audio_input
    assert any("Advanced → Voice" in caption.value for caption in test.caption)
    _click(test, "Suggest descriptions")
    assert test.error[0].value == "Say or type something first."
    assert not _calls(fake, "catalog__suggest")


def test_when_nothing_fits_it_says_so_and_keeps_the_words():
    reply = {**NOTHING, "not_placed": ["Invoices: bills"]}
    test = _suggested(_fake(catalog__suggest=reply))
    assert "nothing new" in test.info[0].value
    assert "Invoices" in test.warning[0].value
    assert test.text_area[0].value == "Orders are sales"


def test_a_failing_model_keeps_the_words():
    def fail(*_):
        raise ApiError(502, "The AI model could not answer.")

    test = _suggested(_fake(catalog__suggest=fail))
    assert "could not answer" in test.error[0].value
    assert test.text_area[0].value == "Orders are sales"


def test_a_source_that_is_still_read_has_to_wait():
    test = _open_page(_fake(catalog__tables=[]))
    assert not test.text_area and "Try again" in _labels(test)


@pytest.mark.parametrize("describing", [None, 1])
def test_others_only_read_what_was_said(describing):
    fake = _fake(sources__all=[{**SHOP, "description": "Our sales"}])
    test = _open_page(fake, admin=False, describing=describing)
    assert test.title[0].value == "Tables"
    assert "Our sales" in [text.value for text in test.text]
    assert _labels(test) == ["Open"]


def test_the_description_of_a_source_is_edited_by_hand():
    from ui.views.catalog.source_text import edit_source_text

    fake = _fake(catalog__describe_source=None)
    source = {**SHOP, "description": "Old"}
    for typed in (" New ", "  "):
        test = _run(_page(fake, lambda: edit_source_text(source)))
        assert test.text_area[0].value == "Old"
        test.text_area[0].set_value(typed)
        _click(test, "Save")
    assert _calls(fake, "catalog__describe_source") == [(1, "New"), (1, None)]


def test_a_new_source_is_offered_to_be_described():
    def body():
        import streamlit as st

        from ui.views.sources import render

        st.session_state.admin = True
        if "describing" not in st.session_state:
            st.session_state.describe_offer = 2
        render()

    test = _run(_page(_fake(), body))
    assert any("**stock** was added" in text.value for text in test.markdown)
    test.button(key="describe-added").click()
    _run(test)
    assert test.session_state["describing"] == 2
    assert "describe-added" not in [b.key for b in _run(test).button]
