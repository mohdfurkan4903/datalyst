import streamlit as st


def menu_key(name: str) -> str:
    """A menu stays open, over the window it opened, until it is another widget:
    its key changes each time the menus are closed."""
    return f"{name}-{st.session_state.get('menus_closed', 0)}"


def close_menus() -> None:
    st.session_state.menus_closed = st.session_state.get("menus_closed", 0) + 1
