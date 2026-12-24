"""Chats in which Datalyst works out the data source."""

import httpx
import pytest

from tests.unit.test_ui import (
    ONE,
    SHOP,
    STOCK,
    _ask_page,
    _chats,
    _said,
    make_client,
)
from ui.client import ApiError
from ui.session import AUTO

HR = {"id": 3, "name": "hr", "kind": "postgresql", "status": "ready"}


def _choice(source):
    return {k: source[k] for k in ("id", "name", "kind")}


def _answer(source=STOCK, chat=40):
    return {
        "type": "answer",
        "source": _choice(source),
        "answer": {"id": 5, "conversation_id": chat, "result": ONE},
    }


def _suggest(best, *others):
    return {
        "type": "suggestion",
        "question": "how many",
        "source": _choice(best) if best else None,
        "alternatives": [_choice(s) for s in others],
    }


def _calls(fake, name):
    return [c[1] for c in fake.calls if c[0] == name]


def _ask(test, text):
    test.chat_input[0].set_value(text).run()
    assert not test.exception, test.exception


def test_auto_is_the_default_with_several_sources_only():
    picker = _ask_page(_chats(), picked=None).selectbox[0]
    assert picker.value == AUTO and picker.options == ["Auto", "shop", "stock"]
    picker = _ask_page(_chats(sources__all=[SHOP]), picked=None).selectbox[0]
    assert picker.value == "shop" and picker.options == ["shop"]


def test_a_sure_answer_says_its_source_and_the_chat_stays_there():
    fake = _chats(questions__ask_anywhere=_answer())
    test = _ask_page(fake, picked=None)
    _ask(test, "how many")
    assert _said(test)[0] == "how many" and [m.value for m in test.metric] == ["3"]
    assert "Answered from **stock**" in [c.value for c in test.caption]
    assert test.selectbox[0].value == "stock"

    _ask(test, "and now?")
    assert _calls(fake, "questions__ask_anywhere") == [("how many", None)]
    assert _calls(fake, "questions__ask") == [(2, "and now?", 40)]


def test_a_new_chat_after_one_is_auto_again():
    test = _ask_page(_chats(questions__ask_anywhere=_answer()), picked=None)
    _ask(test, "how many")
    test.sidebar.button[0].click().run()
    assert test.title and test.selectbox[0].value == AUTO


@pytest.mark.parametrize(("use", "name"), [(1, "shop"), (3, "hr")])
def test_an_unsure_one_asks_first_and_runs_where_the_person_says(use, name):
    fake = _chats(
        questions__ask_anywhere=_suggest(SHOP, HR), sources__all=[HR, SHOP, STOCK]
    )
    test = _ask_page(fake, picked=None)
    _ask(test, "how many")
    assert _said(test)[1] == (
        "I think **shop** is the right source for this, or did you mean **hr**?"
    )
    assert [b.label for b in test.button if b.label.startswith("Use")] == [
        "Use shop",
        "Use hr",
    ]
    assert fake.count("questions__ask") == 0 and not test.metric

    [button] = [b for b in test.button if b.label == f"Use {name}"]
    button.click().run()
    assert not test.exception, test.exception
    assert _calls(fake, "questions__ask") == [(use, "how many", None)]
    assert _said(test)[0] == "how many" and len(test.chat_message) == 2
    assert [m.value for m in test.metric] == ["3"]
    assert test.selectbox[0].value == name


def test_the_picker_also_answers_which_source_was_meant():
    fake = _chats(
        questions__ask_anywhere=_suggest(None, SHOP), sources__all=[HR, SHOP, STOCK]
    )
    test = _ask_page(fake, picked=None)
    _ask(test, "how many")
    assert "can't tell which source" in _said(test)[1]
    test.selectbox[0].select("hr").run()
    assert not test.exception, test.exception
    assert _calls(fake, "questions__ask") == [(3, "how many", None)]
    assert test.selectbox[0].value == "hr"


def test_another_question_instead_of_a_choice_is_routed_too():
    replies = [_suggest(SHOP, STOCK), _answer()]
    fake = _chats(questions__ask_anywhere=lambda *a: replies.pop(0))
    test = _ask_page(fake, picked=None)
    _ask(test, "how many")
    _ask(test, "how much stock")
    assert not [b for b in test.button if b.label.startswith("Use")]
    assert [m.value for m in test.metric] == ["3"]


def test_a_failed_first_question_is_followed_up_in_its_chat():
    def fail(*_):
        raise ApiError(502, "The AI model could not answer.", 40)

    fake = _chats(questions__ask_anywhere=fail)
    test = _ask_page(fake, picked=None)
    _ask(test, "how many")
    fake.answers["questions__ask_anywhere"] = _answer()
    _ask(test, "again")
    assert _calls(fake, "questions__ask_anywhere") == [
        ("how many", None),
        ("again", 40),
    ]


def test_a_spoken_question_works_without_a_source():
    fake = _chats(
        questions__ask_anywhere=_suggest(SHOP, STOCK),
        questions__transcribe="how many",
        account__me={"voice": True},
    )
    test = _ask_page(fake, picked=None)
    test.session_state["pending"] = {"text": None, "files": [], "said": b"wav"}
    test.run()
    assert _calls(fake, "questions__transcribe") == [(None, b"wav")]
    assert _said(test)[0] == ":material/mic: how many"
    test.button(key="use-1-1").click().run()
    assert _calls(fake, "questions__ask") == [(1, "how many", None)]
    assert _said(test)[0] == ":material/mic: how many"


def test_a_suggested_question_goes_to_its_own_source():
    example = {"id": 4, "question": "Stock now?", "source": _choice(STOCK)}
    fake = _chats(questions__examples_anywhere=[example])
    test = _ask_page(fake, picked=None)
    test.button(key="suggest-4").click().run()
    assert not test.exception, test.exception
    assert _calls(fake, "questions__ask") == [(2, "Stock now?", None)]
    assert test.selectbox[0].value == "stock"


def test_a_personal_source_is_named_as_in_the_picker():
    mine = {"id": 3, "name": "uploads-1", "kind": "files", "status": "ready"}
    fake = _chats(
        questions__ask_anywhere=_suggest(mine, SHOP), sources__all=[SHOP, mine]
    )
    test = _ask_page(fake, picked=None)
    _ask(test, "how many")
    assert "**My uploads**" in _said(test)[1]


def test_the_client_leaves_the_source_out():
    seen = []

    def handler(request):
        seen.append((request.method, request.url.path))
        return httpx.Response(200, json={"text": "hi"})

    client = make_client(handler)
    client.questions.ask_anywhere("hi")
    assert client.questions.transcribe(None, b"wav") == "hi"
    client.questions.transcribe(3, b"wav")
    client.questions.examples_anywhere(3)
    assert seen == [
        ("POST", "/api/ask"),
        ("POST", "/api/transcribe"),
        ("POST", "/api/sources/3/transcribe"),
        ("GET", "/api/examples"),
    ]


@pytest.mark.parametrize(
    ("cookie", "expected"),
    [("1.3", "hr"), ("1.0", AUTO), ("2.3", AUTO), ("1.99", AUTO), ("x", AUTO)],
)
def test_the_source_picked_last_is_back_after_a_refresh(monkeypatch, cookie, expected):
    monkeypatch.setattr(
        "streamlit.runtime.context.ContextProxy.cookies",
        property(lambda self: {"datalyst_source": cookie}),
    )
    page = _ask_page(_chats(sources__all=[SHOP, STOCK, HR]), None)
    assert not page.exception
    assert page.selectbox[0].value == expected


def test_a_picked_source_is_kept_in_the_browser():
    page = _ask_page(_chats(sources__all=[SHOP, STOCK, HR]), None).run()
    page.selectbox[0].select("hr").run()
    assert page.session_state.source_cookie == "1.3"
    page.selectbox[0].select(AUTO).run()
    assert page.session_state.source_cookie == "1.0"
