import streamlit as st

from ui.session import call, client, may_upload
from ui.speech import speak

NEW_CHAT = None


def current_chat() -> dict:
    """The chat this browser tab shows: its saved part and its new messages."""
    if "chat" not in st.session_state:
        start_chat(None)
    return st.session_state.chat


def start_chat(source_id: int | None) -> dict:
    number = st.session_state.get("chats_opened", 0) + 1
    st.session_state.chats_opened = number
    st.session_state.chat = {
        "number": number,
        "source": source_id,  # None: Datalyst works it out from the first question
        "settled": 0,  # how often Datalyst or a suggestion set the source
        "conversation": NEW_CHAT,
        "past": [],
        "messages": [],
        "asking": None,  # the message being answered
        # Decided once: a box that changes loses the question being sent.
        "can_attach": may_upload(),
    }
    return st.session_state.chat


def open_chat(conversation_id: int | None) -> None:
    speak("")  # the chat being left may be talking
    if conversation_id is NEW_CHAT:
        start_chat(None)  # on the source the person last picked, or Auto
        return
    opened = call(lambda: client().chats.open(conversation_id))
    if opened is None:
        return
    chat = start_chat(opened["conversation"]["source_id"])
    chat.update(conversation=conversation_id, past=opened["entries"])


def settle_on_source(chat: dict, source_id: int) -> None:
    """This chat is about one source from now on, and its picker shows it."""
    chat["source"] = source_id
    chat["settled"] += 1


def add_user_message(chat: dict, **content) -> None:
    """``content`` is ``text``, with ``spoken`` if it was said, or ``files``."""
    chat["messages"].append({"role": "user", **content})


def add_reply(chat: dict, **content) -> None:
    """``content`` is one of ``answer``, ``upload``, ``stopped``, ``error`` and
    ``suggestion``. An answer can say which source it is ``from``."""
    chat["messages"].append({"role": "assistant", **content})
