"""Which table is open. It stays open while other pages are visited."""

import streamlit as st

NO_TABLE = (None, "")


def opened_table() -> tuple[int | None, str]:
    """The id of its source, and its name with the schema."""
    return st.session_state.get("table_view") or NO_TABLE


def open_table(source_id: int, name: str) -> None:
    st.session_state.table_view = (source_id, name)


def open_table_list() -> None:
    st.session_state.table_view = None
