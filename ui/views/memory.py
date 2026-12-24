import streamlit as st

from ui.design import nothing_yet, page_title, row, rows
from ui.session import (
    call,
    clear_form,
    client,
    form_key,
    needed,
    source_label,
    succeeded,
)

ORIGINS = {"user": "added by you", "agent": "learned from a chat"}


def render() -> None:
    if page_title(
        "Memory",
        "Definitions and preferences Datalyst uses in all your chats. Only you see "
        "them. You can also just say “remember that revenue means paid orders”.",
        action="Add memory",
    ):
        add_memory()
    sources = {s["id"]: source_label(s) for s in needed(client().sources.all)}
    memories = needed(client().memories.all)
    if not memories:
        nothing_yet("Nothing remembered yet.")
        return
    with rows("memories"):
        for memory in memories:
            _row(memory, sources)
    _clear()


def _row(memory: dict, sources: dict[int, str]) -> None:
    where = (
        "All data"
        if memory["source_id"] is None
        else sources.get(memory["source_id"], "Removed data")
    )
    origin = ORIGINS.get(memory["origin"], memory["origin"])
    with row(f"memory-{memory['id']}", memory["text"], f"{where} · {origin}"):
        if st.button("Forget", key=f"forget-{memory['id']}") and succeeded(
            lambda: client().memories.delete(memory["id"])
        ):
            st.rerun()


def _clear() -> None:
    with st.popover("Forget everything", type="tertiary"):
        st.write("Forget everything here? This cannot be undone.")
        if st.button("Forget everything", type="primary", key="clear-memory") and (
            succeeded(client().memories.clear, "Memory cleared")
        ):
            st.rerun()


@st.dialog("Add memory")
def add_memory() -> None:
    sources = {s["id"]: source_label(s) for s in needed(client().sources.all)}
    with st.form(form_key("add-memory"), border=False):
        text = st.text_area(
            "What should Datalyst remember?",
            max_chars=1000,
            placeholder="Revenue means the total of paid and shipped orders",
        )
        source = st.selectbox(
            "Use it for",
            [None, *sources],
            format_func=lambda id_: "All data" if id_ is None else sources[id_],
        )
        if st.form_submit_button("Add memory", type="primary"):
            if not text.strip():
                st.error("Write what Datalyst should remember.")
                return
            if call(lambda: client().memories.add(text.strip(), source), "Remembered"):
                clear_form("add-memory")
                st.rerun()
