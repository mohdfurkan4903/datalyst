"""One request at a time goes to the server, and the page waits for the reply. It
goes on in the background: a click anywhere stops the page's run, and would lose the
answer and which chat it is in."""

from collections.abc import Callable
from concurrent.futures import Future, wait

import streamlit as st

from ui.client import ApiError
from ui.session import attempt, client, in_background
from ui.speech import speak
from ui.views.ask.bubble import bubble, show_question
from ui.views.ask.current_chat import NEW_CHAT, add_reply, add_user_message
from ui.views.ask.no_data import how_to_get_data
from ui.views.ask.replies import keep_answer, keep_files, keep_speech

# While answering, Streamlit's own Stop would leave the box locked: the one under the
# question is the one to use.
_NO_OTHER_STOP = """<style>
[data-testid="stStatusWidget"] { display: none; }
</style>"""


def start_asking(chat: dict, request: dict, sources: list[dict]) -> None:
    if not request["files"] and chat["source"] is None and not sources:
        if request["text"]:
            add_user_message(chat, text=request["text"])
        problem = f"There is no data to ask about yet. {how_to_get_data()}"
        add_reply(chat, error=problem)
        return
    future = in_background(_server_call(chat, request))
    chat["asking"] = {"asked": request, "future": future, "open": True}


def _server_call(chat: dict, request: dict) -> Callable[[], dict | str]:
    # The call runs outside Streamlit, so everything it needs is looked up here.
    api, source_id = client(), chat["source"]
    if request["files"]:
        return lambda: api.files.attach(request["files"])
    if request["said"] is not None:
        return lambda: api.questions.transcribe(source_id, request["said"])

    text, conversation_id = request["text"], chat["conversation"]
    stopped = chat.pop("stopped", None) if conversation_id is NEW_CHAT else None

    def ask() -> dict:
        # The chat's first question was stopped: only its answer says which
        # chat this is.
        joined = _conversation_of(stopped) if stopped else conversation_id
        if source_id is None:
            return api.questions.ask_anywhere(text, joined)
        return api.questions.ask(source_id, text, joined)

    return ask


def _conversation_of(question: Future) -> int | None:
    """The chat a question ended up in, whether or not it was answered."""
    try:
        reply = question.result()
    except ApiError as error:
        return error.conversation_id
    answer = reply.get("answer") or reply
    return answer.get("conversation_id")


def finish_asking(chat: dict) -> None:
    """Wait for the reply, keep it, and draw the page again."""
    job = chat["asking"]
    st.html(_NO_OTHER_STOP)
    speak("")  # don't talk over the new question
    _wait_for_reply(chat, job)
    if job.pop("open", False):  # only one run may keep it
        chat["asking"], chat["answered"] = None, True
        _keep_reply(chat, job)
    st.rerun()


def _wait_for_reply(chat: dict, job: dict) -> None:
    request, future = job["asked"], job["future"]
    if request["files"]:
        with bubble("assistant"), st.container(), st.spinner("Reading your files…"):
            wait([future])
    elif request["said"] is not None:
        with bubble("user"), st.container(), st.spinner("Listening…"):
            wait([future])
    else:
        with bubble("user"):
            show_question(request["text"], request.get("spoken"))
        with bubble("assistant"):
            above_stop = st.container()
            st.button(
                "Stop",
                icon=":material/stop_circle:",
                key="stop-answer",
                type="tertiary",
                on_click=stop_asking,
                args=(chat,),
            )
            with above_stop, st.spinner("Working on it…"):
                wait([future])


def _keep_reply(chat: dict, job: dict) -> None:
    request, future = job["asked"], job["future"]
    reply, error = attempt(future.result)
    if request["files"]:
        keep_files(chat, request, reply, error)
    elif request["said"] is not None:
        keep_speech(chat, request, reply, error)
    else:
        keep_answer(chat, request, reply, future.exception())


def stop_asking(chat: dict) -> None:
    """Give up on the answer. The server still finishes it, so it is in the chat
    when that is opened again."""
    job = chat["asking"]
    if job is None or not job.pop("open", False):
        return  # the answer came first
    request = job["asked"]
    spoken = request.get("spoken", False)
    add_user_message(chat, text=request["text"], spoken=spoken)
    add_reply(chat, stopped=True)
    chat["stopped"] = job["future"]
    chat["asking"] = None
