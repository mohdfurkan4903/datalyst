import uuid

import streamlit as st
from streamlit.delta_generator import DeltaGenerator

from ui.design import plain

CHATS_SHOWN = 30
MORE_CHATS = 200  # as many as the API gives at once

CLOSE_NOW = """<script>
if (window.innerWidth < 768)
  document.querySelector('[data-testid="stSidebarCollapseButton"] button')?.click();
</script>"""


def chat_list(place: DeltaGenerator, chats: list[dict], open_id: int | None) -> None:
    """New chat, then earlier chats. A click is kept in ``open_chat`` for the page."""
    with place:
        with st.container(key="new-chat"):
            st.button(
                "New chat",
                icon=":material/edit_square:",
                type="tertiary",
                width="stretch",
                on_click=_request_chat,
                args=(None,),
            )
        if chats:
            _earlier_chats(chats, open_id)


def chats_needed() -> int:
    """How many to load: one more than are shown tells that there are more."""
    return max(MORE_CHATS, _shown() + 1)


def close_on_phone() -> None:
    """On a phone the list covers the page: out of the way once a chat is picked."""
    with st.container(key=f"close-{uuid.uuid4().hex}"):
        st.html(CLOSE_NOW, unsafe_allow_javascript=True)


def _earlier_chats(chats: list[dict], open_id: int | None) -> None:
    st.caption("Recent")
    most_shown = _shown()
    with st.container(key="chats"):
        for chat in chats[:most_shown]:
            _chat_button(chat, is_open=chat["id"] == open_id)
        if len(chats) > most_shown:
            st.button(
                "Show more", type="tertiary", width="stretch", on_click=_show_more
            )


def _chat_button(chat: dict, is_open: bool) -> None:
    # page_style.py marks the open chat by this key.
    with st.container(key="open-chat" if is_open else f"chat-{chat['id']}"):
        st.button(
            plain(chat["title"]),
            key=f"open-{chat['id']}",
            type="tertiary",
            width="stretch",
            on_click=_request_chat,
            args=(chat["id"],),
        )


def _request_chat(chat_id: int | None) -> None:
    st.session_state.open_chat = chat_id


def _show_more() -> None:
    st.session_state.chats_shown = _shown() // MORE_CHATS * MORE_CHATS + MORE_CHATS


def _shown() -> int:
    return st.session_state.get("chats_shown", CHATS_SHOWN)
