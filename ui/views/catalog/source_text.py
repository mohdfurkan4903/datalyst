"""What a source is about, in the words of an admin."""

import streamlit as st

from ui.session import clear_form, client, form_key, is_admin, succeeded, voice_ready
from ui.views.catalog.describing import start_describing


def show_source_text(source: dict) -> None:
    if source.get("description"):
        st.text(source["description"])
    if not is_admin():
        return
    with st.container(horizontal=True):
        st.button(
            describe_label(),
            icon=":material/mic:" if voice_ready() else ":material/edit_note:",
            on_click=start_describing,
            args=(source,),
        )
        if st.button("Edit source description", type="tertiary"):
            edit_source_text(source)


def describe_label() -> str:
    return "Describe by speaking" if voice_ready() else "Describe in your own words"


@st.dialog("Source description")
def edit_source_text(source: dict) -> None:
    st.caption(
        "What this data is about, and what holds for all of it. Datalyst uses it to "
        "answer questions and to find the right source."
    )
    form_name = f"source-text-{source['id']}"
    form = form_key(form_name)
    with st.form(form, border=False):
        text = st.text_area(
            "Description",
            value=source.get("description") or "",
            placeholder="Sales of all shops since 2020. Amounts are in euros.",
            max_chars=2000,
            key=f"{form}-text",
        )
        if st.form_submit_button("Save", type="primary") and succeeded(
            lambda: client().catalog.describe_source(
                source["id"], text.strip() or None
            ),
            "Saved",
        ):
            clear_form(form_name)
            st.rerun()
