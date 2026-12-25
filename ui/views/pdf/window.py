import json
from collections.abc import Callable

import streamlit as st

from ui.design import count, written
from ui.views.pdf.file_names import name_once_checked
from ui.views.pdf.pdf_file import show_file
from ui.views.pdf.review_state import current_review, end_review, redraw_window, waiting

# Adds the approved files; returns what went wrong, or None.
AddTables = Callable[[list[tuple[str, bytes]], dict], str | None]


def review(
    kind: str,
    approved: AddTables,
    cancelled: Callable[[dict], None] = lambda about: None,
) -> None:
    """Show the window if PDFs of this ``kind`` wait to be checked."""
    if waiting(kind):
        _window(approved, cancelled)


# Closed by its buttons only: a stray key or click would lose the corrections.
@st.dialog("Check the tables", width="large", dismissible=False)
def _window(approved: AddTables, cancelled: Callable[[dict], None]) -> None:
    current = current_review()
    if current is None:
        return
    file = current["files"][len(current["approved"])]
    tables = show_file(current, file)
    with st.container(horizontal=True):
        if tables is not None and _add_button(len(tables)):
            _approve(current, file["name"], tables, approved)
        if st.button("Cancel"):
            ended = end_review()
            if ended is not None:
                cancelled(ended["about"])
            st.rerun()


def _add_button(table_count: int) -> bool:
    label = f"Add {count(table_count, 'table')}" if table_count else "Add tables"
    return st.button(label, type="primary", disabled=table_count == 0)


def _approve(
    current: dict, file_name: str, tables: list[dict], approved: AddTables
) -> None:
    """Go on with the next PDF, or add the tables of all of them after the last."""
    names = [table["name"] for table in tables]
    if not all(names) or len(set(names)) < len(names):
        st.error("Give every table a name of its own.")
        return
    content = json.dumps({"tables": tables}).encode()
    files = [*current["approved"], (name_once_checked(file_name), content)]
    if len(files) < len(current["files"]):
        current["approved"] = files
        redraw_window()  # ends this run
    with st.spinner("Adding…"):
        error = approved(files, current["about"])
    if error is not None:
        st.error(written(error))
        return
    end_review()
    st.rerun()
