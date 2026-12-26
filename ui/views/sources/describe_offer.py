"""Right after a source was added is the best moment to say what its data means."""

import streamlit as st

from ui.design import plain
from ui.session import go_to_page, is_admin, source_label
from ui.views.catalog import describe_label, start_describing

OFFER = "describe_offer"


def offer_to_describe(source: dict) -> None:
    st.session_state[OFFER] = source["id"]


def show_describe_offer(sources: list[dict]) -> None:
    added = [each for each in sources if each["id"] == st.session_state.get(OFFER)]
    if not added or not is_admin():
        return
    with st.container(border=True):
        st.write(
            f"**{plain(source_label(added[0]))}** was added. Tell Datalyst what the "
            "data means, and its answers get better. You can also do this later, under "
            "Tables."
        )
        describe_button(added[0], key="describe-added")


def describe_button(source: dict, key: str) -> None:
    if st.button(describe_label(), key=key):
        st.session_state.pop(OFFER, None)
        start_describing(source)
        go_to_page("tables")
