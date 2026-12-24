import streamlit as st

from ui.views.sources.navigation import open_list
from ui.views.sources.upload_notes import keep_upload_notes


def show_as_added(source: dict) -> None:
    """Back to the list, with a message, once the page is drawn again."""
    keep_upload_notes(source.get("notes"))
    # The name can differ from what was typed: "Sales 2024" is kept as "sales-2024".
    st.toast(f"Added as **{source['name']}**; its tables appear within a minute")
    open_list()
