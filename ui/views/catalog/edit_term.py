from collections.abc import Sequence

import streamlit as st

from ui.design import plain
from ui.session import call, clear_form, client, form_key


@st.dialog("Business term")
def edit_term(
    source_id: int, saved: dict | None = None, known: Sequence[str] = ()
) -> None:
    """Change the ``saved`` term, or add one beside those already ``known``."""
    form_name = f"term-{source_id}-{saved['id'] if saved else 'new'}"
    form = form_key(form_name)
    with st.form(form, border=False):
        term, definition, query = _term_fields(form, saved or {})
        if not st.form_submit_button("Save", type="primary"):
            return
        if not term or not definition:
            st.error("Enter the term and what it means.")
        elif not any(character.isalnum() for character in term):
            st.error("A term needs a letter or a number.")
        elif term.lower() in [each.lower() for each in known]:
            st.error(f"“{plain(term)}” is already there. Use its Edit button.")
        elif call(
            lambda: client().catalog.save_term(
                source_id, term, definition, query or None
            ),
            "Saved",
        ):
            clear_form(form_name)
            st.rerun()


def _term_fields(form: str, saved: dict) -> tuple[str, str, str]:
    """The term, its meaning and the query that works it out."""
    term = st.text_input(
        "Term",
        value=saved.get("term", ""),
        placeholder="Net revenue",
        disabled=bool(saved),
        key=f"{form}-term",
    )
    definition = st.text_area(
        "Meaning",
        value=saved.get("definition", ""),
        placeholder="Total of paid orders, without tax",
        key=f"{form}-definition",
    )
    query = st.text_area(
        "Query that works it out (optional)",
        value=saved.get("sql_hint") or "",
        placeholder="SELECT sum(amount) FROM orders WHERE status = 'paid'",
        key=f"{form}-hint",
    )
    # A saved term is found by its name, so exactly as it was saved.
    return saved.get("term") or term.strip(), definition.strip(), query.strip()
