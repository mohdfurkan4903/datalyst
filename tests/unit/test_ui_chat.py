"""One message at a time: the box is locked while one is answered. A click elsewhere
stops the page's run, and must not lose the answer or which chat it is in."""

import threading

import pytest

from tests.unit.test_ui import ONE, STOCK, _ask_page, _chats, _said
from ui.client import ApiError
from ui.session import in_background
from ui.views.ask import messages, page
from ui.views.ask.asking import stop_asking
from ui.views.ask.read_aloud import READ_ALOUD

HR = {"id": 3, "name": "hr", "kind": "postgresql", "status": "ready"}


class Server:
    """Answers when let go, and keeps chats as Datalyst does."""

    def __init__(self, fail=()):
        self.go = threading.Event()
        self.started = threading.Event()
        self.fail = fail
        self.asked = []

    def ask(self, source, question, conversation):
        self.asked.append((source, question, conversation))
        chat = conversation or 100 + len(self.asked)
        number = len(self.asked)
        self.started.set()
        assert self.go.wait(20)
        if question in self.fail:
            raise ApiError(502, "The AI model could not answer.", chat)
        return {
            "id": 1000 + number,
            "conversation_id": chat,
            "result": {**ONE, "rows": [[number]]},
        }


def _busy(test, server, question):
    """A chat whose question is being answered, its run stopped by a click."""
    test.session_state["pending"] = {"text": question, "files": [], "said": None}
    chat = test.session_state["chat"]
    api = test.session_state["client"]
    source, conversation = chat["source"], chat["conversation"]
    chat["asking"] = {
        "asked": test.session_state["pending"],
        "future": in_background(
            lambda: api.questions.ask(source, question, conversation)
        ),
        "open": True,
    }
    del test.session_state["pending"]
    assert server.started.wait(5)
    return chat


def test_the_box_is_locked_while_a_question_is_answered(monkeypatch):
    locked = []
    box = page.question_box
    monkeypatch.setattr(
        page, "question_box", lambda locked_=False, **k: _seen(locked, box, k)
    )
    server = Server()
    server.go.set()
    test = _ask_page(_chats(questions__ask=server.ask))
    test.chat_input[0].set_value("first").run()
    test.chat_input[0].set_value("second").run()
    assert locked.count(True) == 2 and locked[-1] is False
    assert not test.chat_input[0].disabled
    assert server.asked == [(1, "first", None), (1, "second", 101)]


def _seen(locked, box, options):
    locked.append(options.get("locked", False))
    return box(**options)


def test_a_click_while_waiting_loses_nothing():
    server = Server()
    test = _ask_page(_chats(questions__ask=server.ask))
    chat = _busy(test, server, "first")
    server.go.set()
    test.run()
    assert _said(test)[0] == "first" and [m.value for m in test.metric] == ["1"]
    assert chat["conversation"] == 101 and chat["asking"] is None
    assert len(server.asked) == 1  # not asked again


def test_a_stopped_question_stays_in_the_chat_and_so_does_the_next():
    server = Server()
    test = _ask_page(_chats(questions__ask=server.ask))
    chat = _busy(test, server, "first")
    stop_asking(chat)
    stop_asking(chat)  # a second click
    test.run()
    assert _said(test) == ["first"]
    assert "Stopped" in [c.value for c in test.caption]
    assert not test.metric and not test.chat_input[0].disabled

    server.go.set()
    test.chat_input[0].set_value("second").run()
    assert server.asked == [(1, "first", None), (1, "second", 101)]
    assert [m.value for m in test.metric] == ["2"]


def test_a_stopped_question_that_fails_still_keeps_one_chat():
    server = Server(fail=("first",))
    server.go.set()
    test = _ask_page(_chats(questions__ask=server.ask))
    chat = _busy(test, server, "first")
    stop_asking(chat)
    test.chat_input[0].set_value("second").run()
    assert server.asked[1] == (1, "second", 101)


def test_a_stop_after_the_answer_came_changes_nothing():
    server = Server()
    server.go.set()
    test = _ask_page(_chats(questions__ask=server.ask))
    test.chat_input[0].set_value("first").run()
    stop_asking(test.session_state["chat"])
    test.run()
    assert [m.value for m in test.metric] == ["1"]
    assert "Stopped" not in [c.value for c in test.caption]


def test_after_a_failed_first_question_the_next_joins_its_chat():
    server = Server(fail=("first",))
    server.go.set()
    test = _ask_page(_chats(questions__ask=server.ask))
    test.chat_input[0].set_value("first").run()
    assert "could not answer" in test.error[0].value
    test.chat_input[0].set_value("second").run()
    assert server.asked[1] == (1, "second", 101)


def test_leaving_while_waiting_shows_only_the_chat_that_is_open():
    server = Server()
    test = _ask_page(_chats(questions__ask=server.ask))
    _busy(test, server, "first")
    test.button(key="open-8").click().run()
    assert not test.chat_input[0].disabled
    server.go.set()
    test.run()
    assert _said(test) == ["asked in 8"]
    test.chat_input[0].set_value("and now?").run()
    assert server.asked[-1] == (2, "and now?", 8)


def test_a_file_and_its_question_go_one_after_the_other():
    server = Server()
    server.go.set()
    uploaded = {
        "source": {"id": 2},
        "tables": [{"table": "t", "columns": ["a"], "rows": 1, "replaced": False}],
    }
    fake = _chats(questions__ask=server.ask, files__attach=uploaded)
    test = _ask_page(fake)
    test.session_state["pending"] = {
        "text": "in the file?",
        "files": [("t.csv", b"a\n1")],
        "said": None,
    }
    test.run()
    assert not test.exception, test.exception
    assert fake.count("files__attach") == 1
    assert server.asked == [(2, "in the file?", None)]
    assert test.selectbox[0].value == "stock"


@pytest.mark.parametrize("aloud", [True, False])
def test_a_spoken_question_can_be_stopped_while_it_is_read(monkeypatch, aloud):
    said = []
    monkeypatch.setattr(messages, "speak", said.append)
    server = Server()
    server.go.set()
    fake = _chats(
        questions__ask=server.ask,
        questions__transcribe="how many orders",
        account__me={"voice": True},
    )
    test = _ask_page(fake)
    test.session_state[READ_ALOUD] = aloud
    test.session_state["pending"] = {"text": None, "files": [], "said": b"wav"}
    test.run()
    assert server.asked == [(1, "how many orders", None)]
    assert _said(test)[0] == ":material/mic: how many orders"
    assert [s for s in said if s] == (["N: 1."] if aloud else [])
    assert bool([b for b in test.button if b.help == "Stop reading"]) is aloud
    test.run()
    assert len([s for s in said if s]) == int(aloud)  # said once


@pytest.mark.parametrize(
    "what", ["questions__ask", "files__attach", "questions__transcribe"]
)
def test_an_unexpected_failure_does_not_block_the_chat(what):
    def broken(*args):
        raise RuntimeError("bug")

    fake = _chats(**{what: broken}, account__me={"voice": True})
    test = _ask_page(fake)
    test.session_state["pending"] = {
        "text": "hi",
        "files": [("t.csv", b"a")] if what == "files__attach" else [],
        "said": b"wav" if what == "questions__transcribe" else None,
    }
    test.run()
    assert not test.exception and "could not complete" in test.error[0].value
    fake.answers[what] = {"id": 5, "conversation_id": 7, "result": ONE}
    fake.answers["questions__ask"] = {"id": 5, "conversation_id": 7, "result": ONE}
    test.chat_input[0].set_value("again").run()
    assert not test.exception and [m.value for m in test.metric] == ["3"]


@pytest.mark.parametrize("what", ["files__attach", "questions__transcribe"])
def test_nothing_that_was_sent_is_lost_without_a_word(what):
    def refused(*args):
        raise ApiError(400, "That did not work.")

    test = _ask_page(_chats(**{what: refused}, account__me={"voice": True}))
    test.session_state["pending"] = {
        "text": "the typed part",
        "files": [("t.csv", b"a")] if what == "files__attach" else [],
        "said": b"wav",
    }
    test.run()
    assert "the typed part" in " ".join(_said(test))
    error = test.error[0].value
    assert "That did not work" in error
    assert ("spoken question was not sent" in error) is (what == "files__attach")


def test_an_expired_session_signs_out_once():
    def expired(*args):
        raise ApiError(401, "Sign in again.")

    test = _ask_page(_chats(questions__ask=expired))
    test.chat_input[0].set_value("hi").run()
    assert not test.exception
    assert "Your session ended" in test.session_state["login_notice"]


@pytest.mark.parametrize("left", [[STOCK], [HR, STOCK], []])
def test_a_question_is_kept_when_the_source_is_gone(left):
    fake = _chats()
    test = _ask_page(fake)
    test.chat_input[0].set_value("first").run()

    def refuse(*_):
        raise ApiError(403, "You do not have access to this data source.")

    fake.answers.update(sources__all=left, questions__ask=refuse)
    test.chat_input[0].set_value("second").run()
    assert [m.value for m in test.metric] == ["3"]  # the answer from before
    assert _said(test)[-1] == "second"
    assert "You do not have access" in test.error[0].value
    assert "Start a new chat" in test.info[0].value
    assert not test.selectbox and not test.chat_input[0].disabled

    test.sidebar.button[0].click().run()
    assert not test.exception and not test.info
    assert test.title[0].value == "What do you want to know?"
