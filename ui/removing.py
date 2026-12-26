"""Buttons for what can't be undone: they need a second click, on something chosen."""

from typing import Any

import streamlit as st


def asks_first(label: str, question: str, key: str) -> bool:
    """A button for what can't be undone: True when it was pressed again below the
    question."""
    with st.popover(label, key=f"ask-{key}"):
        st.write(question)
        return st.button(label, type="primary", key=key)


def choose_to_remove(
    label: str, what: str, names_by_id: dict, warning: str, button: str, key: str
) -> Any | None:
    """A button for removing one of several things: the id of the chosen one when the
    button in it was pressed. Nothing is chosen before, nor after: a double click must
    not remove the next one too."""
    choice = f"{key}-choice"
    if st.session_state.get(choice) not in names_by_id:
        st.session_state[choice] = None  # or it stays on what was removed
    with st.popover(label, key=f"ask-{key}"):
        chosen = st.selectbox(
            what,
            list(names_by_id),
            format_func=names_by_id.get,
            placeholder="Choose",
            key=choice,
        )
        st.caption(warning)
        is_clicked = st.button(
            button, type="primary", disabled=chosen is None, key=f"{key}-chosen"
        )
    return chosen if is_clicked else None
