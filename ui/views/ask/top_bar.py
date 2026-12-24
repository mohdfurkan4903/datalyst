"""The source picker and the menu above an open chat."""

import streamlit as st

from ui.session import client, succeeded, voice_ready
from ui.views.ask.current_chat import NEW_CHAT, current_chat
from ui.views.ask.read_aloud import read_aloud_switch
from ui.views.ask.source_picker import source_picker


def show_top_bar(sources: list[dict], titles: dict[int, str]) -> int | None:
    """Returns the id of the picked source; None for Auto."""
    with st.container(
        key="icons-chat", horizontal=True, horizontal_alignment="distribute"
    ):
        source_id = source_picker(sources)
        _chat_options(current_chat()["conversation"], titles)
    return source_id


def _chat_options(conversation_id: int | None, titles: dict[int, str]) -> None:
    has_voice = voice_ready()
    is_saved = conversation_id is not NEW_CHAT
    if not (has_voice or is_saved):
        return
    with st.popover(
        "Chat options",
        icon=":material/more_horiz:",
        type="tertiary",
        help="Chat options",
        key=f"chat-options-{conversation_id}-{_renames()}",  # a new name closes it
    ):
        if has_voice:
            read_aloud_switch()
        if is_saved:
            _rename_form(conversation_id, titles.get(conversation_id, ""))
            st.divider()
            _delete_button(conversation_id)


def _rename_form(conversation_id: int, title: str) -> None:
    # Filled in once, so that what is typed stays when the name changes or the chat
    # goes away in another window.
    key = f"chat-name-{conversation_id}-{_renames()}"
    if key not in st.session_state:
        st.session_state[key] = title
    with st.form(f"rename-{conversation_id}", border=False):
        # No max_chars: it would drop a longer name that is pasted, without a word.
        name = st.text_input("Chat name", key=key)
        is_submitted = st.form_submit_button("Rename")
    if is_submitted and succeeded(
        lambda: client().rename_conversation(conversation_id, name)
    ):
        st.session_state.renames = _renames() + 1
        st.rerun()


def _renames() -> int:
    return st.session_state.get("renames", 0)


def _delete_button(conversation_id: int) -> None:
    st.write("Delete this chat? Datalyst will no longer remember it.")
    is_clicked = st.button(
        "Delete chat", icon=":material/delete:", key=f"delete-chat-{conversation_id}"
    )
    if is_clicked and succeeded(lambda: client().delete_conversation(conversation_id)):
        st.session_state.open_chat = NEW_CHAT
        st.rerun()
