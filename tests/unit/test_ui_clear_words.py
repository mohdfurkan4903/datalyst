"""What a page says before something is deleted, and when an entry can't be used."""

import numpy as np
import pytest

from tests.unit.test_ui import SHOP, FakeClient, _page
from ui.session.names import user_names
from ui.speech.words import say_value


def run(fake, body):
    test = _page(fake, body).run()
    assert not test.exception, test.exception
    return test


def press(test, label):
    next(b for b in test.button if b.label == label).click().run()
    assert not test.exception, test.exception
    return test


def said(elements) -> str:
    return " ".join(str(each.value) for each in elements)


@pytest.mark.parametrize("number", [1234567, np.int64(1234567)])
def test_a_whole_number_has_separators(number):
    assert say_value(number) == "1,234,567"


@pytest.mark.parametrize(
    ("term", "answer"),
    [("NET revenue", "already there"), ("..", "a letter or a number")],
)
def test_a_term_does_not_replace_another_unasked(term, answer):
    from ui.views.catalog.edit_term import edit_term

    fake = FakeClient()
    test = run(fake, lambda: edit_term(1, known=["Net revenue"]))
    test.text_input[0].set_value(term)
    test.text_area[0].set_value("Something else")
    press(test, "Save")
    assert answer in said(test.error) and fake.calls == []


@pytest.mark.parametrize(("email", "password"), [("", ""), ("a@x.io", "")])
def test_an_empty_sign_in_is_not_called_wrong(email, password):
    from ui.entry_pages import login_page

    fake = FakeClient()
    test = run(fake, login_page)
    test.text_input[0].set_value(email)
    test.text_input[1].set_value(password)
    press(test, "Sign in")
    assert said(test.error) == "Enter your email and password." and fake.calls == []


@pytest.mark.parametrize("days", [0, 400])
def test_a_token_says_how_long_it_can_last(days):
    from ui.views.connect.new_token import show_new_token

    fake = FakeClient()
    test = run(fake, lambda: show_new_token(365, "http://x/mcp"))
    test.text_input[0].set_value("Laptop")
    test.number_input[0].set_value(days)
    press(test, "Create token")
    assert said(test.error) == "A token can last 1 to 365 days." and fake.calls == []


def test_the_same_password_is_no_new_one():
    from ui.sidebar.change_password import change_password_form

    fake = FakeClient()
    test = run(fake, change_password_form)
    for field in test.text_input:
        field.set_value("same-password-1")
    press(test, "Change password")
    assert "your current password" in said(test.error) and fake.calls == []


def test_removing_a_person_names_what_goes_with_them():
    from ui.views.users.remove_person import remove_person

    test = run(FakeClient(), lambda: remove_person(2))
    assert "their chats and memories" in said(test.markdown)


def test_the_own_uploads_are_called_that_when_deleted():
    from ui.views.sources.manage_source import manage_as_owner

    mine = {**SHOP, "kind": "files", "name": "uploads-1", "status_detail": None}
    mine["llm_data_policy"] = "rows"
    test = run(FakeClient(), lambda: manage_as_owner(mine))
    assert "Delete **My uploads**" in said(test.markdown)
    assert "Your chats" in said(test.markdown)
    assert "uploads-1" not in said(test.markdown)


def test_people_with_one_name_are_told_apart(monkeypatch):
    people = [
        {"id": 1, "name": "Sam", "email": "sam@x.io"},
        {"id": 2, "name": "Sam", "email": "sam@y.io"},
        {"id": 3, "name": "Jo", "email": "jo@x.io"},
        {"id": 4, "name": "", "email": "no-name@x.io"},
    ]
    fake = FakeClient(users__all=people)
    monkeypatch.setattr("ui.session.names.client", lambda: fake)
    monkeypatch.setattr("ui.session.names.needed", lambda get: get())
    names = list(user_names().values())
    assert names == ["Sam (sam@x.io)", "Sam (sam@y.io)", "Jo", "no-name@x.io"]


def test_users_are_told_that_a_page_is_for_admins():
    def body():
        import streamlit as st

        from ui.navigation import _allowed_pages, _make_pages

        st.session_state.admin = False
        pages = _allowed_pages(_make_pages(st.container()))
        st.text(",".join(sorted(page.url_path for page in pages)))

    paths = said(run(FakeClient(), body).text).split(",")
    assert {"people", "model", "advanced", "activity"} <= set(paths)
