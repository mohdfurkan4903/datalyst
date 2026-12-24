import streamlit as st

from ui.results.menus import close_menus
from ui.session import call, client


def promote_button(entry_id: int, key: str) -> None:
    if st.button(
        "Save as example",
        icon=":material/bookmark_add:",
        key=f"promote-{key}",
        help="Reuse this query for similar questions",
        on_click=close_menus,
    ):
        call(
            lambda: client().questions.promote(entry_id), "Saved as a verified example"
        )
