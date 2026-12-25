import streamlit as st

from ui.design import section
from ui.session import clear_form, client, form_key, succeeded
from ui.views.catalog.table_texts import description_in_use, is_described_by_person

WHOLE_TABLE = None


def edit_description(source_id: int, table_name: str, table: dict) -> None:
    section(
        "Edit a description",
        "What you write is kept, and used instead of the automatic one.",
    )
    choices = {
        WHOLE_TABLE: table,
        **{column["name"]: column for column in table["columns"]},
    }
    column_name = st.selectbox(
        "Describe",
        list(choices),
        format_func=_choice_label,
        key=f"describe-{table_name}",
    )
    form_name = f"description-{table_name}-{column_name!r}"
    text, is_saved, is_reset = _description_form(
        form_key(form_name), choices[column_name]
    )
    if is_saved and not text:
        st.error("Write a description first.")
        return
    if not (is_saved or is_reset):
        return
    new_text = text if is_saved else None
    message = "Saved" if is_saved else "The automatic description is used again"
    if succeeded(
        lambda: client().catalog.describe(source_id, table_name, column_name, new_text),
        message,
    ):
        clear_form(form_name)
        st.rerun()


def _choice_label(column_name: str | None) -> str:
    if column_name is WHOLE_TABLE:
        return "The table itself"
    return column_name or "(a column without a name)"


def _description_form(key: str, described: dict) -> tuple[str, bool, bool]:
    """What was typed, and whether to save it or to go back to the automatic one."""
    with st.form(key, border=False):
        text = st.text_area(
            "Description",
            value=description_in_use(described) or "",
            max_chars=2000,
            key=f"{key}-text",
        )
        with st.container(horizontal=True):
            is_saved = st.form_submit_button("Save", type="primary")
            is_reset = is_described_by_person(described) and st.form_submit_button(
                "Use the automatic one", type="tertiary"
            )
    return text.strip(), is_saved, is_reset
