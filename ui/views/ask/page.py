import streamlit as st
from streamlit.delta_generator import DeltaGenerator

from ui.session import client, last_known
from ui.sidebar import chat_list, chats_needed, close_on_phone
from ui.views import pdf
from ui.views.ask.asking import finish_asking, start_asking
from ui.views.ask.current_chat import current_chat, open_chat, start_chat
from ui.views.ask.home import show_home
from ui.views.ask.messages import show_messages
from ui.views.ask.question_box import put_cursor_in_question_box, question_box
from ui.views.ask.sending import keep_cancelled_text, send, send_checked_tables
from ui.views.ask.source_suggestion import is_choosing_source, use_source
from ui.views.ask.top_bar import show_top_bar


def render(sidebar: DeltaGenerator | None = None) -> None:
    sources = last_known("sources", client().sources.all)
    saved_chats = _chats_about(sources)
    _open_requested_chat()
    chat_list(sidebar or st.sidebar, saved_chats, current_chat()["conversation"])

    chat = current_chat()
    pdf.review("chat", send_checked_tables, keep_cancelled_text)
    has_pending = "pending" in st.session_state
    is_started = chat["past"] or chat["messages"] or chat["asking"] or has_pending
    # Emptied at once when the chat starts. Without it, what the home page showed
    # would stay, faded, until the first answer is there.
    home = st.empty()
    if not is_started:
        with home.container():
            show_home(sources)
        return

    if _has_lost_source(chat, sources):
        # The chat stays on screen, and a question asked in it gets a reply.
        st.info(
            "This chat's data source was removed, or you no longer have access to "
            "it. Start a new chat to ask about other data."
        )
    elif sources:
        titles = {saved["id"]: saved["title"] for saved in saved_chats}
        picked = show_top_bar(sources, titles)
        if picked != chat["source"]:
            chat = _change_source(chat, picked)
            if not has_pending:
                st.rerun()
    if has_pending and not chat["asking"]:
        start_asking(chat, st.session_state.pop("pending"), sources)
    _show_chat(chat)


def _chats_about(sources: list[dict]) -> list[dict]:
    """Not the chats about a source this user can no longer use."""
    source_ids = {source["id"] for source in sources}
    chats = last_known("chats", lambda: client().chats.all(chats_needed()))
    return [chat for chat in chats if chat["source_id"] in source_ids]


def _has_lost_source(chat: dict, sources: list[dict]) -> bool:
    source_ids = {source["id"] for source in sources}
    return chat["source"] is not None and chat["source"] not in source_ids


def _open_requested_chat() -> None:
    if "open_chat" not in st.session_state:
        return
    open_chat(st.session_state.open_chat)
    # Only now: another click may stop this run at any point before.
    del st.session_state["open_chat"]
    close_on_phone()


def _change_source(chat: dict, picked: int | None) -> dict:
    """The chat to go on with, after another source was picked."""
    if picked is not None and is_choosing_source(chat):
        use_source(chat, picked)  # that answers which source was meant
        return chat
    return start_chat(picked)


def _show_chat(chat: dict) -> None:
    show_messages(chat)
    request = question_box(locked=chat["asking"] is not None)
    if request:
        # Drawn again with the box locked, before asking: one message at a time.
        send(request)
    if chat["asking"]:
        finish_asking(chat)
    elif chat.pop("answered", False):
        put_cursor_in_question_box(chat)
