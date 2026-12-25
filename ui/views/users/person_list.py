import streamlit as st

from ui.design import ago, row, rows
from ui.views.users.navigation import open_person
from ui.views.users.person import is_me, name_of
from ui.views.users.roles import ROLES


def show_person_list(users: list[dict]) -> None:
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
