import streamlit as st


def opened_person() -> int | None:
    """The id of the user whose page is open, or None for the list."""
    return st.session_state.get("person_view")


def open_person(user_id: int) -> None:
    st.session_state.person_view = user_id


def open_list() -> None:
    st.session_state.person_view = None
