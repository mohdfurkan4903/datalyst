import streamlit as st

from ui.design import back, page_title
from ui.session import client, needed
from ui.views.users.add_person_window import add_person
from ui.views.users.group_list import show_group_list
from ui.views.users.group_page import show_group
from ui.views.users.navigation import (
    GROUPS,
    PEOPLE,
    first_tab,
    open_group_list,
    open_list,
    opened_group,
    opened_person,
)
from ui.views.users.person_list import show_person_list
from ui.views.users.person_page import show_person


def render() -> None:
    """The lists of people and groups, or one person or group."""
    users = needed(client().users.all)
    groups = needed(client().groups.all)
    for user in users:
        if user["id"] == opened_person():
            back("All people", open_list)
            show_person(user, groups)
            return
    for group in groups:
        if group["id"] == opened_group():
            back("All groups", open_group_list)
            show_group(group, users)
            return
    _show_lists(users, groups)


def _show_lists(users: list[dict], groups: list[dict]) -> None:
    is_clicked = page_title(
        "People",
        "Who can sign in. Users ask questions; admins also manage data, people and "
        "settings.",
        action="Add person",
    )
    if is_clicked:
        add_person()
    people_tab, groups_tab = st.tabs([PEOPLE, GROUPS], default=first_tab())
    with people_tab:
        show_person_list(users)
    with groups_tab:
        show_group_list(groups, users)
