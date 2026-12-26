"""What an admin switched off is not offered, and a page says so."""

import pytest

from tests.unit.test_ui import SHOP, FakeClient, _ask_page, _chats, _page, _said
from ui.views import memory
from ui.views.ask import question_box
from ui.views.sources import render as data_page
from ui.views.sources.navigation import ADD_DATA

UPLOADS_OFF = {"uploads": False}


def _as_user(body):
    def app():
        import streamlit as st

        st.session_state.admin = False
        st.session_state.user = {"id": 2, "email": "u@x.io", "role": "analyst"}
        body()

    return app


def _labels(test):
    return [button.label for button in test.button]


@pytest.mark.parametrize(("me", "is_offered"), [({}, True), (UPLOADS_OFF, False)])
def test_data_is_added_only_where_it_is_allowed(me, is_offered):
    fake = FakeClient(account__me=me, sources__all=[SHOP])
    test = _page(fake, _as_user(data_page)).run()
    assert not test.exception, test.exception
    assert ("Add data" in _labels(test)) is is_offered

    # Turned off while the form was open.
    test.session_state["data_view"] = ADD_DATA
    test.run()
    assert not test.exception, test.exception
    assert bool(test.tabs) is is_offered


def test_without_uploads_the_data_page_sends_people_to_an_admin():
    test = _page(FakeClient(account__me=UPLOADS_OFF), _as_user(data_page)).run()
    said = " ".join(m.value for m in [*test.markdown, *test.caption, *test.info])
    assert "Ask an admin" in said and "Upload" not in said


@pytest.mark.parametrize(
    ("me", "hint", "files"),
    [
        ({}, "Ask, or attach a file with +", "multiple"),
        (UPLOADS_OFF, "Ask a question", False),
        ({**UPLOADS_OFF, "voice": True}, "Ask a question", False),
    ],
)
def test_files_are_attached_only_where_it_is_allowed(monkeypatch, me, hint, files):
    boxes = []
    draw = question_box.st.chat_input

    def seen(placeholder, **options):
        boxes.append((placeholder, options["accept_file"]))
        return draw(placeholder, **options)

    monkeypatch.setattr(question_box.st, "chat_input", seen)
    fake = _chats(account__me=me)
    test = _ask_page(fake)
    test.chat_input[0].set_value("how many").run()
    assert _said(test)[0] == "how many" and fake.count("questions__ask") == 1
    assert set(boxes) == {(hint, files)}


def test_a_switch_during_a_chat_does_not_lose_the_question():
    fake = _chats()
    test = _ask_page(fake)
    fake.answers["account__me"] = UPLOADS_OFF
    del test.session_state["limits"]  # as after a minute
    test.chat_input[0].set_value("how many").run()
    assert _said(test)[0] == "how many" and fake.count("questions__ask") == 1

    test.sidebar.button[0].click().run()
    assert test.chat_input[0].placeholder == "Ask a question"


@pytest.mark.parametrize(
    ("me", "hint"), [({}, "Attach a CSV"), (UPLOADS_OFF, "Ask an admin")]
)
def test_a_question_without_any_data_is_kept_and_answered(me, hint):
    from ui.views.ask import render

    fake = FakeClient(account__me=me)
    test = _page(fake, _as_user(render)).run()
    test.chat_input[0].set_value("how many orders").run()
    assert _said(test)[0] == "how many orders"
    assert test.error[0].value.startswith("There is no data to ask about yet")
    assert hint in test.error[0].value
    assert not fake.count("questions__ask_anywhere")


@pytest.mark.parametrize(
    ("settings", "says_remember", "notice"),
    [
        ({}, True, None),
        ({"enabled": True, "learn": False}, False, None),
        ({"enabled": False, "learn": True}, False, "Memory is turned off"),
    ],
)
def test_the_memory_page_promises_only_what_works(settings, says_remember, notice):
    fake = FakeClient(account__me={"memory": settings})
    test = _page(fake, _as_user(memory.render)).run()
    assert not test.exception, test.exception
    about = " ".join(caption.value for caption in test.caption)
    assert ("just say" in about) is says_remember
    notices = [info.value for info in test.info]
    assert [n for n in notices if "turned off" in n] == (
        [f"{notice}, so chats don't use these. Ask an admin to turn it on."]
        if notice
        else []
    )
    assert ("Add memory" in _labels(test)) is (notice is None)


@pytest.mark.parametrize("kind", ["files", "sqlite-upload", "google-sheets"])
@pytest.mark.parametrize(("me", "is_offered"), [({}, True), (UPLOADS_OFF, False)])
def test_a_source_is_changed_only_where_it_is_allowed(kind, me, is_offered):
    from ui.views.sources import upload_panel

    at = "2026-01-01T00:00:00+00:00"
    sheet = {"title": "Shop", "tables": ["orders"], "fetched_at": at, "link": "x"}
    fake = FakeClient(
        account__me=me,
        files__all=[{"table": "orders", "size_bytes": 9, "updated_at": at}],
        files__database={"size_bytes": 9, "updated_at": at},
        sheets__about={"sheets": [sheet], "service_account": None},
    )
    source = {"id": 4, "kind": kind, "llm_data_policy": "rows"}
    test = _page(fake, _as_user(lambda: upload_panel(source))).run()
    assert not test.exception, test.exception

    offered = {"Add file", "Replace", "Save"} & set(_labels(test))
    assert bool(offered) is is_offered
    said = " ".join(message.value for message in [*test.info, *test.caption])
    assert ("Ask an admin to turn it on" in said) is not is_offered
    assert is_offered or "upload the file again" not in said
    still_there = {"files": "Remove table", "google-sheets": "Fetch now"}
    assert kind not in still_there or still_there[kind] in _labels(test)
