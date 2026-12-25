import streamlit as st


def page_link(name: str, label: str, icon: str | None = None) -> None:
    """A link to another page of the app, by the name navigation.py gave it."""
    page = st.session_state.get("pages", {}).get(name)
    if page is not None:
        st.page_link(page, label=label, icon=icon)
