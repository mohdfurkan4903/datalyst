import streamlit as st

from ui.session import call, clear_form, client, form_key
from ui.views.sheets.sheet_fields import (
    is_private_choice,
    key_file_field,
    links_field,
)

KEEP_KEY = None
REMOVE_KEY = ""


def change_form(source_id: int, about: dict) -> None:
    form_name = f"sheets-{source_id}"
    form = form_key(form_name)
    links = links_field(form, [sheet["link"] for sheet in about["sheets"]])
    has_stored_key = bool(about["service_account"])
    is_private = is_private_choice(form, "Who can open them", has_stored_key)
    key = REMOVE_KEY
    if is_private:
        new_key = key_file_field(form, "New key (JSON). Empty keeps the one now used")
        key = KEEP_KEY if new_key is None else new_key
    if not st.button("Save", type="primary", key=f"{form}-save"):
        return
    if not links:
        st.error("Keep at least one link, or delete the source.")
    elif is_private and not has_stored_key and not key:
        st.error("Choose the key file of the service account.")
    elif is_private and key == REMOVE_KEY:
        st.error("The key file is empty.")
    else:
        _save(source_id, links, key, form_name)


def _save(source_id: int, links: list[str], key: str | None, form_name: str) -> None:
    with st.spinner("Fetching…"):
        saved = call(lambda: client().sheets.change(source_id, links, key), "Saved")
    if saved:
        clear_form(form_name)
        st.rerun()
