import streamlit as st

from ui.design import nothing_yet, row, rows
from ui.removing import asks_first
from ui.session import client, is_admin, needed, succeeded
from ui.views.catalog.edit_term import edit_term


def show_terms(source: dict) -> None:
    st.caption("Words your company uses, and what they mean in this data.")
    terms = needed(lambda: client().catalog.terms(source["id"]))
    if is_admin() and st.button("Add term", icon=":material/add:"):
        edit_term(source["id"], known=[term["term"] for term in terms])
    if not terms:
        nothing_yet("No business terms yet.")
        return
    with rows("terms"):
        for term in terms:
            _show_term(source["id"], term)


def _show_term(source_id: int, term: dict) -> None:
    with row(f"term-{term['id']}", term["term"], term["definition"]):
        if is_admin():
            _edit_and_delete_buttons(source_id, term)
    if term.get("sql_hint"):
        st.code(term["sql_hint"], language="sql", wrap_lines=True)


def _edit_and_delete_buttons(source_id: int, term: dict) -> None:
    if st.button("Edit", key=f"edit-term-{term['id']}"):
        edit_term(source_id, saved=term)
    is_deleted = asks_first(
        "Delete",
        "Delete this term? Answers no longer use its meaning.",
        key=f"delete-term-{term['id']}",
    )
    if is_deleted and succeeded(
        lambda: client().catalog.delete_term(source_id, term["term"]), "Deleted"
    ):
        st.rerun()
