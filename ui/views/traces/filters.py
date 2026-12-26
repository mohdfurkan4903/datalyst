from typing import NamedTuple

import streamlit as st

from ui.session import is_admin

STATUS = {"ok": "OK", "error": "Failed"}
PLURALS = {"question": "Questions", "query": "Queries", "job": "Background jobs"}


class Filters(NamedTuple):
    """Which traces to show. An empty value lets all of them through."""

    operation: str | None
    status: str | None
    search: str
    everyone: bool


def choose_filters() -> Filters:
    operation_column, status_column, search_column = st.columns([2, 2, 3])
    operations = ["question", "query", "job"] if is_admin() else ["question", "query"]
    operation = operation_column.selectbox(
        "What",
        [None, *operations],
        # Background jobs would bury the questions.
        index=1,
        format_func=_operation_name,
    )
    status = status_column.selectbox(
        "Status", [None, *STATUS], format_func=lambda status: STATUS.get(status, "Any")
    )
    search = search_column.text_input(
        "Search", placeholder="words in the question or SQL"
    )
    everyone = is_admin() and st.toggle(
        "Include everyone",
        value=operation == "job",
        help="Background jobs belong to no user.",
    )
    return Filters(operation, status, search.strip(), everyone)


def _operation_name(operation: str | None) -> str:
    return "Everything" if operation is None else PLURALS[operation]
