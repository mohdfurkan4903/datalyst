import streamlit as st

from ui.session import call, client
from ui.views.connection_form import connection_form
from ui.views.sources.connection_test import show_connection_test


def edit_connection(source: dict) -> None:
    # Keyed, so it stays open while the form reruns on each choice.
    with st.expander("Connection", key=f"conn-open-{source['id']}"):
        current = call(lambda: client().sources.connection(source["id"]))
        if current is None:
            return
        key = f"conn-{source['id']}"
        connection, problems = connection_form(key, current)
        test_column, save_column, _ = st.columns([1, 1, 2])
        if test_column.button("Test connection", key=f"{key}-test", width="stretch"):
            show_connection_test(connection, problems, source["id"])
        if save_column.button(
            "Test and save", type="primary", key=f"{key}-save", width="stretch"
        ):
            _save(source["id"], connection, problems)


def _save(source_id: int, connection: dict, problems: list[str]) -> None:
    if problems:
        st.error(" ".join(problems))
    elif call(
        lambda: client().sources.update(source_id, connection=connection),
        "Connection saved",
    ):
        st.rerun()
