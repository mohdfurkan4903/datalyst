"""Answers in plain English in the web app: the text, the switch and the setup."""

import pytest

from tests.unit.test_ui import FakeClient, _page
from ui.client import ApiError
from ui.speech import spoken_answer

TEXT = "Sales went up by 12% to *4.2* million."
ROWS = {"columns": ["month", "sales"], "row_count": 4, "truncated": False}
ROWS["rows"] = [["2026-01", 1], ["2026-02", 2], ["2026-03", 3], ["2026-04", 4]]
ANSWER = {"id": 1, "question": "Sales?", "query": "SELECT 1", "result": ROWS}


def _run(test):
    test.run()
    assert not test.exception, test.exception
    return test


def _shown(test):
    return [each.value for each in [*test.markdown, *test.text]]


def _option(value, source="default"):
    return {
        "name": "answers.in_words",
        "section": "answers",
        "key": "in_words",
        "section_title": "Answers",
        "description": "About it",
        "type": "boolean",
        "choices": [],
        "default": True,
        "value": value,
        "source": source,
        "env_var": "DATALYST__ANSWERS__IN_WORDS",
        "is_set": True,
    }


def _show(answer):
    from ui.results import show_answer

    return _run(_page(FakeClient(), lambda: show_answer(answer, "k")))


def test_the_text_comes_first_and_replaces_the_sentence_of_the_chart():
    with_text, without = _show({**ANSWER, "text": TEXT}), _show(ANSWER)
    assert "12% to \\*4\\.2\\* million" in _shown(with_text)[0]
    assert not any("The highest is" in text for text in _shown(with_text))
    assert any("The highest is" in text for text in _shown(without))


@pytest.mark.parametrize(
    ("columns", "row", "text", "is_said"),
    [
        (["count"], [2000], "There are 2,000 orders.", True),
        (["count"], [2000], "There are 12,000 orders.", False),
        (["sum"], [1225654.07], "It is 1.2 million.", False),
        (["sum"], [1225654.07], "It is 1,225,654.07 euros.", True),
        (["rate"], [12], "It is 12.5%.", False),
        (["name", "n"], ["Ana", 5], "Ana has 5 orders.", True),
        (["name", "n"], ["Ana", 5], "Ana has the most.", False),
        (["avg"], [None], "There is no value.", False),
        (["day"], ["2026-01-05"], "It was 5 January 2026.", True),
        (["count"], [7], None, False),
    ],
)
def test_one_value_is_not_shown_twice(columns, row, text, is_said):
    from ui.results import show_result

    result = {"columns": columns, "rows": [row], "row_count": 1, "truncated": False}
    page = _page(FakeClient(), lambda: show_result(result, "k", "", "", text))
    test = _run(page)
    assert bool(test.metric or test.markdown) is not is_said


def test_the_text_is_what_is_read_aloud():
    assert spoken_answer({**ANSWER, "text": TEXT}) == TEXT
    assert "went up from 1 to 4" in spoken_answer(ANSWER)


def test_a_chat_opened_again_shows_the_text_before_its_rows():
    from ui.views.ask.past_answers import show_past_answer

    entry = {"id": 7, "question": "Sales?", "status": "success", "sql": "SELECT 1"}
    entry |= {"text": TEXT, "row_count": 4, "source_id": 1}
    test = _run(_page(FakeClient(), lambda: show_past_answer(entry)))
    assert any("12%" in text for text in _shown(test))
    assert any("Show the result" in button.label for button in test.button)
    assert "listen-past-7" in [button.key for button in test.button]


def _switch(value, source="default", **client):
    from ui.views.settings.answers import show_answers

    fake = FakeClient(settings__update=client.get("update"))
    page = _page(fake, lambda: show_answers([_option(value, source)]))
    return fake, _run(page)


def _button(test, label):
    return next(button for button in test.button if button.label == label)


def test_turning_it_on_says_that_rows_are_sent_before_it_is_saved():
    fake, test = _switch(False)
    assert "no rows are sent" in test.info[0].value
    assert _button(test, "Save").disabled
    test.toggle[0].set_value(True)
    _run(test)
    assert "sent to your AI model" in test.warning[0].value
    assert not fake.calls
    _button(test, "Save").click()
    _run(test)
    [(name, args, _)] = fake.calls
    assert (name, args) == ("settings__update", ({"answers.in_words": True}, []))
    assert "From now on" in test.success[0].value


def test_a_failed_save_is_shown():
    def fail(*_):
        raise ApiError(503, "Out of reach")

    _, test = _switch(True, update=fail)
    test.toggle[0].set_value(False)
    _run(test)
    _button(test, "Save").click()
    assert "Out of reach" in _run(test).error[0].value


def test_set_by_the_server_it_is_locked():
    _, test = _switch(False, source="env")
    assert test.toggle[0].disabled and not test.button


@pytest.mark.parametrize(
    ("is_on", "fails"), [(True, False), (False, False), (False, True)]
)
def test_the_first_setup_asks_for_it(monkeypatch, is_on, fails):
    from ui import entry_pages

    def update(*_):
        if fails:
            raise ApiError(503, "Out of reach.")

    monkeypatch.setattr(entry_pages, "set_up", lambda *_: None)
    fake = FakeClient(settings__update=update)
    test = _run(_page(fake, entry_pages.setup_page))
    assert test.toggle[0].value is True
    assert any("sent to your AI model" in caption.value for caption in test.caption)
    test.text_input[1].set_value("ada@example.com")
    test.text_input[2].set_value("a-long-password")
    test.text_input[3].set_value("a-long-password")
    test.toggle[0].set_value(is_on)
    _button(test, "Create account").click()
    _run(test)
    sent = [args for name, args, _ in fake.calls if name == "settings__update"]
    assert sent == ([] if is_on else [({"answers.in_words": False}, [])])
    assert ("setup_problem" in test.session_state) is fails


def test_a_saved_result_that_was_asked_for_is_always_shown():
    from ui.views.ask.past_answers import show_past_answer

    entry = {
        "id": 7,
        "source_id": 1,
        "question": "How many orders?",
        "status": "success",
        "sql": "SELECT count(*) FROM orders",
        "row_count": 1,
        "text": "There are 2,000 orders.",
    }
    result = {"columns": ["count"], "rows": [[2000]], "row_count": 1}

    def page():
        import streamlit as st

        st.session_state["kept_results"] = {7: {**result, "truncated": False}}
        show_past_answer(entry)

    test = _run(_page(FakeClient(), page))
    assert [metric.value for metric in test.metric] == ["2000"]
