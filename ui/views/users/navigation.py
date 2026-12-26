"""Which part of the page is open: the lists, a person or a group."""

import streamlit as st

PEOPLE = "People"
GROUPS = "Groups"


def opened_person() -> int | None:
    """The id of the user whose page is open, or None for the lists."""
    return st.session_state.get("person_view")


def open_person(user_id: int) -> None:
    st.session_state.person_view = user_id


def open_list() -> None:
    st.session_state.person_view = None
    st.session_state.people_tab = PEOPLE


def opened_group() -> int | None:
    return st.session_state.get("group_view")


def open_group(group_id: int) -> None:
    st.session_state.group_view = group_id
    forget_choices()


def choices_from(group: dict, users: list[dict]) -> tuple[dict, list[dict]]:
    """The group and the people as they were when it was opened. A field starts
    again when its choices change, so what someone chose would be lost if another
    admin saved meanwhile."""
    return st.session_state.setdefault("group_choices", (group, users))


def forget_choices() -> None:
    st.session_state.pop("group_choices", None)


def open_group_list() -> None:
    st.session_state.group_view = None
    st.session_state.people_tab = GROUPS


def first_tab() -> str:
    """The list someone comes back to after a person or a group."""
    return st.session_state.get("people_tab", PEOPLE)
