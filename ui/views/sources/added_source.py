import streamlit as st

from ui.session import is_admin
from ui.views.sources.navigation import open_list, open_source
from ui.views.sources.upload_notes import keep_upload_notes


def show_as_added(source: dict) -> None:
    """What an admin sees next, once the page is drawn again: the list, or the new
    source, when they still have to choose who can use it."""
    keep_upload_notes(source.get("notes"))
    # The name can differ from what was typed: "Sales 2024" is kept as "sales-2024".
    st.toast(f"Added as **{source['name']}**; its tables appear within a minute")
    if is_admin() and not source["open_to_all"]:
        open_source(source["id"])  # to choose who can use it
    else:
        open_list()
