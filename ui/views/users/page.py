import streamlit as st

from ui.design import ago, back, page_title, row, rows
from ui.session import client, needed
from ui.views.users.add_person_window import add_person
from ui.views.users.navigation import open_list, open_person, opened_person
from ui.views.users.person import is_me, name_of
from ui.views.users.person_page import show_person
from ui.views.users.roles import ROLES


def render() -> None:
    """The list of people, or one of them."""
    users = needed(client().users.all)
    for user in users:
        if user["id"] == opened_person():
            back("All people", open_list)
            show_person(user)
            return
    _show_list(users)


def _show_list(users: list[dict]) -> None:
    is_clicked = page_title(
        "People",
        "Who can sign in. Users ask questions; admins also manage data, people and "
        "settings.",
        action="Add person",
    )
    if is_clicked:
        add_person()
    with rows("people"):
        for user in users:
            _show_row(user)


def _show_row(user: dict) -> None:
    with row(
        f"person-{user['id']}",
        name_of(user) + (" (you)" if is_me(user) else ""),
        _about(user),
        None if user["active"] else "blocked",
    ):
        st.button(
            "Manage",
            key=f"manage-person-{user['id']}",
            on_click=open_person,
            args=(user["id"],),
        )


def _about(user: dict) -> str:
    parts = [user["email"]] if user["name"] else []  # without a name it is the title
    parts.append(ROLES.get(user["role"], user["role"]))
    last_login = user.get("last_login_at")
    parts.append(f"signed in {ago(last_login)}" if last_login else "never signed in")
    return " · ".join(parts)
