import streamlit as st

from ui.design import back, nothing_yet, page_title
from ui.session import client, needed, source_label
from ui.views.catalog.describing.checking import check_suggestions
from ui.views.catalog.describing.draft import draft_of, stop_describing
from ui.views.catalog.describing.words import ask_for_words


def show_describing(source: dict) -> None:
    back("All tables", stop_describing)
    draft = draft_of(source["id"])
    if draft["suggested"] is not None:
        page_title(
            "Check before saving",
            "Nothing is saved yet. Correct what is wrong, and untick what you don't "
            "want.",
        )
        check_suggestions(source["id"], draft)
        return
    page_title(f"Describe {source_label(source)}")
    if not needed(lambda: client().catalog.tables(source["id"])):
        nothing_yet("Datalyst is still reading this source. Try again in a minute.")
        st.button("Try again")  # a click runs the page again
        return
    ask_for_words(source["id"], draft)
