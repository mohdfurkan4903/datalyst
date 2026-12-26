import streamlit as st

from ui.design import nothing_yet, page_title, row, rows
from ui.removing import asks_first
from ui.session import (
    call,
    clear_form,
    client,
    form_key,
    is_admin,
    learns_from_chats,
    memory_in_use,
    needed,
    source_label,
    succeeded,
)

ORIGINS = {"user": "added by you", "agent": "learned from a chat"}


def render() -> None:
    about = "Definitions and preferences Datalyst uses in all your chats. Only you see them."
    if learns_from_chats():
        about += " You can also just say “remember that revenue means paid orders”."
    if page_title("Memory", about, action="Add memory" if memory_in_use() else None):
        add_memory()
    if not memory_in_use():
        _say_it_is_turned_off()
    sources = {s["id"]: source_label(s) for s in needed(client().sources.all)}
    memories = needed(client().memories.all)
    if not memories:
        nothing_yet("Nothing remembered yet.")
        return
    with rows("memories"):
        for memory in memories:
            _row(memory, sources)
    _clear()


def _say_it_is_turned_off() -> None:
    if is_admin():
        what_to_do = "Turn it on under Advanced → Memory."
    else:
        what_to_do = "Ask an admin to turn it on."
    st.info(f"Memory is turned off, so chats don't use these. {what_to_do}")


def _row(memory: dict, sources: dict[int, str]) -> None:
    where = (
        "All data"
        if memory["source_id"] is None
        else sources.get(memory["source_id"], "Removed data")
    )
    origin = ORIGINS.get(memory["origin"], memory["origin"])
    with row(f"memory-{memory['id']}", memory["text"], f"{where} · {origin}"):
        is_clicked = asks_first(
            "Forget", "Forget this? It can't be undone.", key=f"forget-{memory['id']}"
        )
        if is_clicked and succeeded(
            lambda: client().memories.delete(memory["id"]), "Forgotten"
        ):
            st.rerun()


def _clear() -> None:
    with st.popover("Forget everything", type="tertiary"):
        st.write("Forget everything here? This cannot be undone.")
        if st.button("Forget everything", type="primary", key="clear-memory") and (
            succeeded(client().memories.clear, "Everything forgotten")
        ):
            st.rerun()


@st.dialog("Add memory")
def add_memory() -> None:
    sources = {s["id"]: source_label(s) for s in needed(client().sources.all)}
    with st.form(form_key("add-memory"), border=False):
        # No max_chars: it would drop a longer text that is pasted, without a word.
        text = st.text_area(
            "What should Datalyst remember?",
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
