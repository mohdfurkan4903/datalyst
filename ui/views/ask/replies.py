"""What the server replied goes into the chat. An error does too: a bare ``st.error``
would vanish when the page is drawn again."""

from ui.client import ApiError
from ui.results import keep_result
from ui.session import source_label
from ui.speech import spoken_answer
from ui.views import pdf
from ui.views.ask.current_chat import (
    add_reply,
    add_user_message,
    settle_on_source,
    start_chat,
)
from ui.views.ask.sending import (
    SPOKEN_NOT_SENT,
    send_question_next,
    send_without_files,
)

NOT_ASKED = "Your question was not asked yet: send it again when you are ready."


def keep_speech(
    chat: dict, request: dict, heard: str | None, error: str | None
) -> None:
    """A spoken question, now text: it is asked next, and answered aloud."""
    typed = request["text"]
    if error is not None:
        if typed:  # it can be copied and sent again
            add_user_message(chat, text=typed)
        add_reply(chat, error=error)
        return
    send_question_next(f"{typed}\n\n{heard}" if typed else heard, spoken=True)


def keep_answer(
    chat: dict, request: dict, reply: dict | None, failure: ApiError | None
) -> None:
    spoken = request.get("spoken", False)
    add_user_message(chat, text=request["text"], spoken=spoken)
    if reply is None:
        add_reply(chat, error=failure.message)
        chat["conversation"] = failure.conversation_id or chat["conversation"]
        return
    if reply.get("type") == "suggestion":
        add_reply(chat, suggestion=reply)
        return
    if reply.get("type") == "answer":
        # Datalyst chose the source: say which, and keep the chat there.
        source, answer = reply["source"], reply["answer"]
        settle_on_source(chat, source["id"])
        add_reply(chat, answer=answer, **{"from": source_label(source)})
    else:
        answer = reply
        add_reply(chat, answer=answer)
    keep_result(answer.get("id"), answer.get("result"))
    if answer.get("conversation_id"):
        chat["conversation"] = answer["conversation_id"]
    if spoken:
        chat["say"] = spoken_answer(answer)


def keep_files(
    chat: dict, request: dict, uploaded: dict | None, error: str | None
) -> None:
    """Files attached with +: they join the user's personal source, and the chat
    moves there so the question can be asked right away."""
    names = [pdf.shown_name(name) for name, _ in request["files"]]
    if error is not None:
        add_user_message(chat, files=names)
        _keep_problems(chat, request, error)
        return
    personal_source_id = uploaded["source"]["id"]
    if personal_source_id != chat["source"]:
        chat = start_chat(personal_source_id)
    add_user_message(chat, files=names)
    add_reply(chat, upload=uploaded["tables"])
    if problems := uploaded.get("problems"):
        # The question may be about the file that is missing, so it isn't asked.
        problem = " ".join(problems)
        if request["text"]:
            problem = f"{problem} {NOT_ASKED}"
        _keep_problems(chat, request, problem)
        return
    if request["text"] or request["said"] is not None:
        send_without_files(request)


def _keep_problems(chat: dict, request: dict, error: str) -> None:
    if request["text"]:  # it can be copied and sent again
        add_user_message(chat, text=request["text"])
    if request["said"] is not None:
        error = f"{error} {SPOKEN_NOT_SENT}"
    add_reply(chat, error=error)
