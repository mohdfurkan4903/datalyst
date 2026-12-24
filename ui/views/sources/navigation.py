"""Which part of the page is open. It stays open while other pages are visited."""

import streamlit as st

ADD_DATA = "add"


def opened_view() -> int | str | None:
    """The id of a source, ADD_DATA, or None for the list."""
    return st.session_state.get("data_view")


def open_source(source_id: int) -> None:
    st.session_state.data_view = source_id


def open_add_data() -> None:
    st.session_state.data_view = ADD_DATA


def open_list() -> None:
    st.session_state.data_view = None
