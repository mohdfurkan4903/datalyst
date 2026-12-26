"""Groups on the People page, and choosing them for a source."""

import httpx
import pytest

from tests.unit.test_ui import SHOP, FakeClient, _page
from ui.client import ApiError
from ui.client.client import DatalystClient

ADA = {
    "id": 1,
    "name": "Ada",
    "email": "a@x.io",
    "role": "admin",
    "active": True,
    "last_login_at": None,
}
UMA = {**ADA, "id": 2, "name": "Uma", "email": "u@x.io", "role": "analyst"}
SALES = {"id": 7, "name": "Sales *EU*", "user_ids": [2], "source_ids": [1, 2]}
CLOSED = {**SHOP, "open_to_all": False, "owner_id": None}
OPEN = {**SHOP, "id": 2, "name": "stock", "open_to_all": True, "owner_id": None}


def _people_page(**answers) -> tuple[FakeClient, object]:
    from ui.views.users import render

    fake = FakeClient(
        **{
            "users__all": [ADA, UMA],
            "groups__all": [SALES],
            "sources__all": [CLOSED, OPEN],
            **answers,
        }
    )
    return fake, _page(fake, render).run()


def _access_page(access, groups) -> tuple[FakeClient, object]:
    from ui.views.sources.access import show_access

    fake = FakeClient(
        sources__access=access,
        users__all=[ADA, UMA],
        groups__all=groups,
        sources__set_access={"ok": 1},
    )
    return fake, _page(fake, lambda: show_access(SHOP)).run()


def _click(test, label):
    test = next(b for b in test.button if b.label == label).click().run()
    assert not test.exception, test.exception
    return test


def _sent(fake, name) -> tuple:
    [(_, args, kwargs)] = [c for c in fake.calls if c[0] == name]
    return args, kwargs


def test_without_groups_the_people_page_says_how_to_start():
    _, test = _people_page(groups__all=[])
    assert not test.exception, test.exception
    assert any("No groups yet" in c.value for c in test.caption)


def test_a_group_is_added_with_its_people():
    from ui.views.users.add_group_window import add_group

    fake = FakeClient(groups__create={"id": 8})
    test = _page(fake, lambda: add_group([ADA, UMA])).run()
    _click(test, "Add group")
    assert "Give the group a name" in test.error[0].value
    test.text_input[0].input("Finance")
    test.multiselect[0].select("Uma (u@x.io)")
    _click(test, "Add group")
    assert _sent(fake, "groups__create") == (("Finance", [2]), {})


def test_a_group_is_opened_and_changed():
    fake, test = _people_page(groups__update={"id": 7})
    test.button(key="manage-group-7").click().run()
    assert not test.exception, test.exception
    assert test.title[0].value == "Sales \\*EU\\*"
    # Only what the group opens: everyone can use the other source anyway.
    assert "Can use shop" in [c.value for c in test.caption]
    assert test.multiselect[0].value == ["Uma (u@x.io)"]

    test.text_input[0].input("Sales")
    test.multiselect[0].set_value(["Ada (a@x.io)"])
    _click(test, "Save")
    changed = {"name": "Sales", "user_ids": [1], "known_user_ids": [2]}
    assert _sent(fake, "groups__update") == ((7,), changed)


def test_what_was_chosen_stays_when_another_admin_saves_meanwhile():
    fake, test = _people_page(groups__update={"id": 7})
    test.button(key="manage-group-7").click().run()
    fake.answers["groups__all"] = [{**SALES, "name": "Sales", "user_ids": []}]
    test.multiselect[0].set_value(["Uma (u@x.io)", "Ada (a@x.io)"])
    _click(test, "Save")
    changed = {"user_ids": [2, 1], "known_user_ids": [2]}
    assert _sent(fake, "groups__update") == ((7,), changed)
    # Now with what the other admin changed.
    assert test.multiselect[0].value == []
    assert test.text_input[0].value == "Sales"


def test_a_refused_change_keeps_what_was_chosen():
    def refuse(*_, **__):
        raise ApiError(400, "A group named 'Finance' exists.")

    _, test = _people_page(groups__update=refuse)
    test.button(key="manage-group-7").click().run()
    test.text_input[0].input("Finance")
    _click(test, "Save")
    assert "exists" in test.error[0].value
    assert test.text_input[0].value == "Finance"


def test_deleting_a_group_says_what_its_people_lose():
    fake, test = _people_page(groups__delete=None)
    test.button(key="manage-group-7").click().run()
    assert "**shop**" in test.warning[0].value
    _click(test, "Delete")
    assert _sent(fake, "groups__delete") == ((7,), {})
    assert "All groups" not in [b.label for b in test.button]


def test_the_page_of_a_person_shows_their_groups():
    _, test = _people_page()
    test.button(key="manage-person-2").click().run()
    assert "u@x\\.io · Sales \\*EU\\*" in [c.value for c in test.caption]


def test_a_source_is_shared_with_groups_and_people():
    access = {"open_to_all": False, "user_ids": [], "group_ids": []}
    fake, test = _access_page(access, [SALES])
    assert any("only admins can use it" in c.value for c in test.caption)
    test.multiselect(key="groups-access-1-0").select("Sales *EU*").run()
    assert not any("only admins can use it" in c.value for c in test.caption)
    test.multiselect(key="people-access-1-0").select("Uma (u@x.io)").run()
    _click(test, "Save access")
    assert _sent(fake, "sources__set_access") == ((1, False, [2], [7], access), {})


def test_an_admin_on_the_list_does_not_count_as_someone_chosen():
    access = {"open_to_all": False, "user_ids": [ADA["id"]], "group_ids": []}
    _, test = _access_page(access, [SALES])
    assert any("only admins can use it" in c.value for c in test.caption)


def test_opening_a_source_to_everyone_remembers_its_groups():
    access = {"open_to_all": False, "user_ids": [2], "group_ids": [7]}
    fake, test = _access_page(access, [SALES])
    assert not test.button  # nothing changed yet
    test.radio[0].set_value(True).run()
    _click(test, "Save access")
    assert _sent(fake, "sources__set_access") == ((1, True, [2], [7], access), {})


def test_without_groups_only_people_can_be_chosen():
    access = {"open_to_all": False, "user_ids": [2], "group_ids": []}
    _, test = _access_page(access, [])
    assert [m.label for m in test.multiselect] == ["People"]
    assert any("make a group" in c.value for c in test.caption)


@pytest.mark.parametrize("is_open", [True, False])
def test_who_can_use_an_upload_reaches_the_server(is_open):
    sent = []

    def server(request: httpx.Request) -> httpx.Response:
        sent.append(request.read().decode())
        return httpx.Response(201, json={"id": 1})

    client = DatalystClient("http://api.test", transport=httpx.MockTransport(server))
    client.files.upload_as_source("x", "x.csv", b"a\n1\n", "rows", is_open)
    assert f'name="open_to_all"\r\n\r\n{str(is_open).lower()}' in sent[0]


@pytest.mark.parametrize("is_open", [True, False])
def test_a_source_for_some_people_opens_after_it_is_added(is_open):
    def body():
        from ui.views.sources.added_source import show_as_added

        show_as_added({"id": 5, "name": "lake", "open_to_all": is_open})

    test = _page(FakeClient(), body).run()
    assert not test.exception, test.exception
    assert test.session_state["data_view"] == (None if is_open else 5)


def test_users_are_not_asked_who_can_use_their_upload():
    from ui.views.sources.add_upload import add_upload_form

    test = _page(FakeClient(account__me={}), add_upload_form).run()
    assert "Who can use it" in [r.label for r in test.radio]
    test = _page(FakeClient(account__me={}), _as_user(add_upload_form)).run()
    assert not test.exception, test.exception
    assert "Who can use it" not in [r.label for r in test.radio]


def _as_user(body):
    def page():
        import streamlit as st

        st.session_state.admin = False
        st.session_state.user = {"id": 2, "email": "u@x.io", "role": "analyst"}
        body()

    return page
