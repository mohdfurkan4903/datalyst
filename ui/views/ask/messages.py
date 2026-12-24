import streamlit as st

from ui.design import count, plain, written
from ui.results import show_answer
from ui.speech import speak
from ui.views.ask.bubble import bubble, show_question
from ui.views.ask.past_answers import show_past_answer
from ui.views.ask.read_aloud import reads_aloud
from ui.views.ask.source_suggestion import show_suggestion

COLUMNS_NAMED = 8


def show_messages(chat: dict) -> None:
    for entry in chat["past"]:
        show_past_answer(entry)
    messages = chat["messages"]
    summary = chat.pop("say", None)
    is_read_aloud = summary is not None and reads_aloud()
    if is_read_aloud:
        # The answer just given; its row of icons gets a way to stop it.
        st.session_state.listening = _answer_key(chat, len(messages) - 1)
    for index, message in enumerate(messages):
        with bubble(message["role"]):
            if message["role"] == "user":
                _show_user_message(message)
            else:
                _show_reply(chat, index)
    # After everything is drawn, once: a redraw must not say it again.
    if is_read_aloud:
        speak(summary)


def _answer_key(chat: dict, index: int) -> str:
    return f"{chat['source']}-{index}"


def _show_user_message(message: dict) -> None:
    if message.get("files"):
        st.markdown(":material/attach_file: " + written(", ".join(message["files"])))
    else:
        show_question(message["text"], message.get("spoken"))


def _show_reply(chat: dict, index: int) -> None:
    reply = chat["messages"][index]
    if reply.get("upload"):
        _show_upload(reply["upload"])
    elif reply.get("stopped"):
        st.caption("Stopped")
    elif reply.get("error"):
        st.error(written(reply["error"]))
    elif reply.get("suggestion"):
        is_last = index == len(chat["messages"]) - 1
        can_choose = is_last and not chat["asking"]
        show_suggestion(chat, reply["suggestion"], can_choose=can_choose)
    else:
        if reply.get("from"):
            st.caption(f"Answered from **{plain(reply['from'])}**")
        show_answer(reply["answer"], _answer_key(chat, index))


def _show_upload(tables: list[dict]) -> None:
    for table in tables:
        verb = "Updated" if table["replaced"] else "Added"
        name, rows = plain(table["table"]), count(table["rows"], "row")
        columns = plain(", ".join(table["columns"][:COLUMNS_NAMED]))
        more = "…" if len(table["columns"]) > COLUMNS_NAMED else ""
        st.markdown(f"{verb} **{name}**: {rows} ({columns}{more})")
        for note in table.get("notes") or []:
            st.warning(plain(note))
    st.caption("Ask anything about them. Attach more files with + to combine them.")
