import streamlit as st

from ui.results.menus import close_menus
from ui.traces import show_trace


def trace_toggle(trace_id: str, key: str) -> None:
    """The trace of an answer, opened on request: it is one more API call."""
    if st.toggle("Show how it was answered", key=f"trace-toggle-{key}"):
        show_trace(trace_id, f"answer-{key}")


def trace_button(trace_id: str, key: str) -> None:
    if st.button(
        "How it was answered",
        icon=":material/account_tree:",
        key=f"trace-{key}",
        on_click=close_menus,
    ):
        _trace_window(trace_id, key)


@st.dialog("How it was answered", width="large")
def _trace_window(trace_id: str, key: str) -> None:
    show_trace(trace_id, f"answer-{key}")
