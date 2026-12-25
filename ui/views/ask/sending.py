"""A request is what the person sent: its ``text``, its ``files`` and what was
``said``. It is kept as ``pending`` until the page is drawn again and asks it."""

import streamlit as st

from ui.views import pdf
from ui.views.ask.current_chat import add_reply, add_user_message, current_chat

SPOKEN_NOT_SENT = (
    "Your spoken question was not sent, because the file was not added. Say it "
    "again, or type it."
)


def send(request: dict) -> None:
    """Ask this next; the tables of a PDF are checked by the person first."""
    pdfs = [file for file in request["files"] if _is_pdf(file)]
    if pdfs:
        pdf.start(pdfs, kind="chat", entry=request, chat=current_chat()["number"])
    else:
        st.session_state.pending = request
    st.rerun()


def send_question_next(text: str, **details) -> None:
    st.session_state.pending = {"text": text, "files": [], "said": None, **details}


def send_without_files(request: dict) -> None:
    st.session_state.pending = {**request, "files": []}


def send_checked_tables(tables: list[tuple[str, bytes]], about: dict) -> None:
    """The approved tables go on as files of the message they came with."""
    request = about["entry"]
    other_files = [file for file in request["files"] if not _is_pdf(file)]
    st.session_state.pending = {**request, "files": [*other_files, *tables]}


def keep_cancelled_text(about: dict) -> None:
    """The PDFs were not added. What was typed stays in the chat, to be copied and
    sent again."""
    request, chat = about["entry"], current_chat()
    if chat["number"] != about["chat"]:
        return
    if request["text"]:
        add_user_message(chat, text=request["text"])
        add_reply(chat, stopped=True)
    elif request["said"] is not None:
        add_reply(chat, error=SPOKEN_NOT_SENT)


def _is_pdf(file: tuple[str, bytes]) -> bool:
    name, _ = file
    return pdf.is_pdf(name)
