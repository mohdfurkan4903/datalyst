"""What was asked and how it was answered. Admins see everyone's, users their own."""

import streamlit as st

from ui.session import is_admin
from ui.views import history, traces

VIEWS = {
    "Questions": history.render,
    "Traces": traces.render,
    "Logs": traces.render_logs,
}


def render() -> None:
    st.title("Activity")
    names = list(VIEWS) if is_admin() else ["Questions", "Traces"]
    linked = "trace" in st.query_params
    # One view at a time: tabs would load all of them on every click.
    chosen = st.segmented_control(
        "Show",
        names,
        default="Traces" if linked else "Questions",
        required=True,
        label_visibility="collapsed",
    )
    VIEWS[chosen or "Questions"]()
