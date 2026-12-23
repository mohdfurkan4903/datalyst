from concurrent.futures import Future, wait

import streamlit as st

from ui.client import ApiError
from ui.design import LOGO, count, nothing_yet, plain, written
from ui.results import (
    NOTED,
    answer_actions,
    keep_result,
    show_answer,
    show_failure,
    show_result,
)
from ui.session import (
    attempt,
    call,
    client,
    in_background,
    is_admin,
    last_known,
    needed,
    page_link,
    pick_source,
    source_label,
    succeeded,
    upload_limit_mb,
    voice_ready,
)
from ui.sidebar import CHATS_MOST, chat_list, close_on_phone
from ui.speech import speak, spoken_answer, watch_microphone
from ui.views import pdf
from ui.views.settings import model_ready

SUGGESTIONS_SHOWN = 3
READ_ALOUD = "read-aloud"
NEW_CHAT = None

FILE_TYPES = ["csv", "tsv", "txt", "xlsx", "xlsm", "parquet", "parq", "pq", "pdf"]
INPUT_HINT = "Ask, or attach a file with +"
# While answering, Streamlit's own Stop would leave the box locked: the one under the
# question is the one to use.
_NO_OTHER_STOP = """<style>
[data-testid="stStatusWidget"] { display: none; }
</style>"""
# A locked box loses the cursor. Give it back, unless the user has moved on to
# something else, or it would open a phone's keyboard over the answer.
_READY_TO_TYPE = """<script>
(() => {
  if (!window.matchMedia("(pointer: fine)").matches) return;
  let tries = 0;
  const timer = setInterval(() => {
    const box = document.querySelector('[data-testid="stChatInput"] textarea');
    const at = document.activeElement;
    const elsewhere = at && at.matches("input, textarea, button, a");
    if (elsewhere || ++tries > 20) clearInterval(timer);
    else if (box && !box.disabled) { box.focus(); clearInterval(timer); }
  }, 100);
})();
</script>"""


def render(sidebar=None) -> None:
    sources = last_known("sources", client().sources)
    # Not those about a source this user can no longer use.
    usable = {s["id"]: s for s in sources}
    chats = [
        c
        for c in last_known("chats", lambda: client().conversations(limit=CHATS_MOST))
        if c["source_id"] in usable
    ]
    if "open_chat" in st.session_state:
        _open(st.session_state.open_chat)
        # Only now: another click may stop this run at any point before.
        del st.session_state["open_chat"]
        close_on_phone()
    chat_list(sidebar or st.sidebar, chats, _chat()["conversation"])

    chat = _chat()
    pdf.review("chat", _pdfs_checked, _pdfs_left)
    sent = "pending" in st.session_state
    if not (chat["past"] or chat["messages"] or chat["asking"] or sent):
        _home(sources)
        return

    if sources:
        picked = _top_bar(sources, {c["id"]: c["title"] for c in chats})
        if chat["source"] != picked:
            if picked is not None and _open_suggestion(chat):
                _use_source(chat, picked)  # that answers which source was meant
            else:
                # Another source was picked: that is another chat.
                chat = _start(picked)
            if not sent:
                st.rerun()
    if sent and not chat["asking"]:
        _begin(chat, st.session_state.pop("pending"), sources)
    _show_chat(chat)
    entry = _question_box(locked=chat["asking"] is not None)
    if entry:
        # Drawn again with the box locked, before asking: one message at a time.
        _send(entry)
    if chat["asking"]:
        _finish(chat)
    elif chat.pop("answered", False):
        with st.container(key=f"ready-{len(chat['messages'])}"):
            st.html(_READY_TO_TYPE, unsafe_allow_javascript=True)


def _send(entry: dict) -> None:
    pdfs = [f for f in entry["files"] if pdf.is_pdf(f[0])]
    if pdfs:
        pdf.start(pdfs, kind="chat", entry=entry, chat=_chat()["number"])
    else:
        st.session_state.pending = entry
    st.rerun()


def _pdfs_checked(tables: list[tuple[str, bytes]], about: dict) -> None:
    """The approved tables go on as files of the message they came with."""
    entry = about["entry"]
    others = [f for f in entry["files"] if not pdf.is_pdf(f[0])]
    st.session_state.pending = {**entry, "files": [*others, *tables]}


def _pdfs_left(about: dict) -> None:
    """Cancelled. What was typed stays in the chat, to be copied and sent again."""
    text, chat = about["entry"]["text"], _chat()
    if text and chat["number"] == about["chat"]:
        chat["messages"].append({"role": "user", "text": text})
        chat["messages"].append({"role": "assistant", "stopped": True})


def _home(sources: list[dict]) -> None:
    """A new chat: one box, and what it will ask."""
    st.space("large")
    st.title("What do you want to know?", text_alignment="center", anchor=False)
    with st.container():  # inside a container the box stays here, not at the bottom
        entry = _question_box()
    if entry:
        # Drawn again as a chat, with the box at the bottom, before asking.
        _send(entry)
    if not sources:
        _no_sources()
        return
    with st.container(horizontal=True, horizontal_alignment="center"):
        source = _picker(sources)
    _chat()["source"] = source
    _suggestions(source)


def _no_sources() -> None:
    if not is_admin():
        nothing_yet(
            "Attach a CSV, Excel, Parquet or PDF file to start, or ask an admin for "
            "access to a data source."
        )
        return
    ready = model_ready(needed(client().settings))
    with st.container(border=True):
        st.markdown("**Two steps to your first answer**")
        page_link(
            "model",
            "Choose the AI model" + (" (done)" if ready else ""),
            icon=":material/check_circle:" if ready else ":material/counter_1:",
        )
        page_link("data", "Add a database or a file", icon=":material/counter_2:")


def _question_box(locked: bool = False) -> dict | None:
    """What was asked: typed, spoken, attached, or a mix of them."""
    voice = voice_ready()
    if voice:
        watch_microphone()
    entry = st.chat_input(
        INPUT_HINT,
        accept_file="multiple",
        file_type=FILE_TYPES,
        max_upload_size=upload_limit_mb(),
        accept_audio=voice,
        disabled=locked,
    )
    if not entry:
        return None
    # Without voice the entry has no audio at all, and asking for it is an error.
    said = entry.audio.getvalue() if voice and entry.audio is not None else None
    files = [(f.name, f.getvalue()) for f in entry.files]
    return {"text": entry.text or None, "files": files, "said": said}


def _begin(chat: dict, asked: dict, sources: list[dict]) -> None:
    """Send one message. It goes on in the background: a click anywhere stops this
    run, and would lose the answer and which chat it is in."""
    api, source = client(), chat["source"]
    if asked["files"]:
        files = asked["files"]
        future = in_background(lambda: api.attach_files(files))
    elif source is None and not sources:
        st.info("Attach a CSV, Excel, Parquet or PDF file with + to get started.")
        return
    elif asked["said"] is not None:
        said = asked["said"]
        future = in_background(lambda: api.transcribe(source, said))
    else:
        text, conversation = asked["text"], chat["conversation"]
        stopped = chat.pop("stopped", None) if conversation is NEW_CHAT else None

        def ask() -> dict:
            # The chat's first question was stopped: only its answer says which
            # chat this is.
            joined = _chat_of(stopped) if stopped else conversation
            if source is None:
                return api.ask_anywhere(text, joined)
            return api.ask(source, text, joined)

        future = in_background(ask)
    chat["asking"] = {"asked": asked, "future": future, "open": True}


def _finish(chat: dict) -> None:
    """Wait for the message being answered, and keep the answer."""
    job = chat["asking"]
    asked, future = job["asked"], job["future"]
    st.html(_NO_OTHER_STOP)
    speak("")  # don't talk over the new question
    if asked["files"]:
        bubble, doing = _bubble("assistant"), "Reading your files…"
    elif asked["said"] is not None:
        bubble, doing = _bubble("user"), "Listening…"
    else:
        with _bubble("user"):
            st.markdown(_as_sent(asked["text"], asked.get("spoken")))
        bubble, doing = _bubble("assistant"), "Working on it…"
    with bubble:
        working = st.container()
        if not asked["files"] and asked["said"] is None:
            st.button(
                "Stop",
                icon=":material/stop_circle:",
                key="stop-answer",
                type="tertiary",
                on_click=_stop,
                args=(chat,),
            )
        with working, st.spinner(doing):
            wait([future])
    if job.pop("open", False):  # only one run may keep it
        chat["asking"], chat["answered"] = None, True
        result, error = attempt(future.result)
        if asked["files"]:
            _keep_files(chat, asked, result, error)
        elif asked["said"] is not None:
            _keep_speech(chat, asked, result, error)
        else:
            _keep_answer(chat, asked, result, future.exception())
    st.rerun()


def _as_sent(text: str, spoken: bool | None) -> str:
    return (":material/mic: " if spoken else "") + written(text)


def _stop(chat: dict) -> None:
    """Give up on the answer. The server still finishes it, so it is in the chat
    when that is opened again."""
    job = chat["asking"]
    if job is None or not job.pop("open", False):
        return  # the answer came first
    asked = job["asked"]
    chat["messages"].append(
        {"role": "user", "text": asked["text"], "spoken": asked.get("spoken", False)}
    )
    chat["messages"].append({"role": "assistant", "stopped": True})
    chat["stopped"] = job["future"]
    chat["asking"] = None


def _chat_of(asked: Future) -> int | None:
    """The chat a question ended up in, whether or not it was answered."""
    try:
        result = asked.result()
        return (result.get("answer") or result).get("conversation_id")
    except ApiError as e:
        return e.conversation_id


def _top_bar(sources: list[dict], titles: dict[int, str]) -> int | None:
    with st.container(
        key="icons-chat", horizontal=True, horizontal_alignment="distribute"
    ):
        source = _picker(sources)
        chat = _chat()
        voice = voice_ready()
        saved = chat["conversation"]
        if voice or saved is not NEW_CHAT:
            with st.popover(
                "Chat options",
                icon=":material/more_horiz:",
                type="tertiary",
                help="Chat options",
                key=f"chat-options-{saved}-{_renames()}",  # a new name closes it
            ):
                if voice:
                    _read_aloud_switch()
                if saved is not NEW_CHAT:
                    _rename(saved, titles.get(saved, ""))
                    st.divider()
                    _delete(saved)
    return source


def _renames() -> int:
    return st.session_state.get("renames", 0)


def _rename(conversation_id: int, title: str) -> None:
    # Filled in once, so that what is typed stays when the name changes or the chat
    # goes away in another window.
    key = f"chat-name-{conversation_id}-{_renames()}"
    if key not in st.session_state:
        st.session_state[key] = title
    with st.form(f"rename-{conversation_id}", border=False):
        # No max_chars: it would drop a longer name that is pasted, without a word.
        name = st.text_input("Chat name", key=key)
        renamed = st.form_submit_button("Rename")
    if renamed and succeeded(
        lambda: client().rename_conversation(conversation_id, name)
    ):
        st.session_state.renames = _renames() + 1
        st.rerun()


def _delete(conversation_id: int) -> None:
    st.write("Delete this chat? Datalyst will no longer remember it.")
    if st.button(
        "Delete chat", icon=":material/delete:", key=f"delete-chat-{conversation_id}"
    ) and succeeded(lambda: client().delete_conversation(conversation_id)):
        st.session_state.open_chat = NEW_CHAT
        st.rerun()


def _bubble(role: str):
    return st.chat_message(role, avatar=LOGO if role == "assistant" else None)


def _show_chat(chat: dict) -> None:
    for entry in chat["past"]:
        _past_entry(entry)
    aloud = chat.pop("say", None)
    if aloud is not None and _reads_aloud():
        # The answer just given; its row of icons gets a way to stop it.
        st.session_state.listening = f"{chat['source']}-{len(chat['messages']) - 1}"
    for index, message in enumerate(chat["messages"]):
        with _bubble(message["role"]):
            if message.get("files"):
                st.markdown(
                    ":material/attach_file: " + written(", ".join(message["files"]))
                )
            elif message["role"] == "user":
                st.markdown(_as_sent(message["text"], message.get("spoken")))
            elif message.get("upload"):
                _show_upload(message["upload"])
            elif message.get("stopped"):
                st.caption("Stopped")
            elif message.get("error"):
                st.error(written(message["error"]))
            elif message.get("suggestion"):
                _show_suggestion(chat, message, last=index == len(chat["messages"]) - 1)
            else:
                if message.get("from"):
                    st.caption(f"Answered from **{plain(message['from'])}**")
                show_answer(message["answer"], f"{chat['source']}-{index}")
    # After everything is drawn, once: a redraw must not say it again.
    if aloud is not None and _reads_aloud():
        speak(aloud)


def _show_suggestion(chat: dict, message: dict, last: bool) -> None:
    """Nothing was run yet: the person says which source they meant."""
    suggestion = message["suggestion"]
    best, others = suggestion["source"], suggestion["alternatives"]
    if best:
        other = "another one"
        if len(others) == 1:
            other = f"**{plain(source_label(others[0]))}**"
        st.markdown(
            f"I think **{plain(source_label(best))}** is the right source for this"
            + (f", or did you mean {other}?" if others else ". Shall I use it?")
        )
    else:
        st.markdown("I can't tell which source this is about. Which one should I use?")
    if not last or chat["asking"]:
        return
    with st.container(horizontal=True):
        for choice in [best, *others] if best else others:
            st.button(
                f"Use {plain(source_label(choice))}",
                key=f"use-{chat['number']}-{choice['id']}",
                type="primary" if choice is best else "secondary",
                on_click=_use_source,
                args=(chat, choice["id"]),
            )
    st.caption("Nothing was run yet. The list above has all your sources.")


def _open_suggestion(chat: dict) -> bool:
    """Whether the last message asks which source to use."""
    return bool(chat["messages"]) and "suggestion" in chat["messages"][-1]


def _use_source(chat: dict, source_id: int) -> None:
    """The person chose the source: ask the same question again, now there."""
    if not _open_suggestion(chat):
        return  # a second click
    chat["messages"].pop()
    question = chat["messages"].pop()
    _settle(chat, source_id)
    st.session_state.pending = {
        "text": question["text"],
        "files": [],
        "said": None,
        "spoken": question["spoken"],
    }


def _settle(chat: dict, source_id: int) -> None:
    """This chat is about one source from now on, and its picker shows it."""
    chat["source"] = source_id
    chat["settled"] += 1


def _reads_aloud() -> bool:
    """This session's choice. Off in every new session until turned on."""
    return bool(st.session_state.get(READ_ALOUD, False))


def _read_aloud_switch() -> None:
    # Kept apart from the widget: Streamlit forgets a widget's value when the user
    # looks at another page, but this session's choice should stay.
    before = _reads_aloud()
    on = st.toggle(
        "Read answers aloud",
        value=before,
        key=f"{READ_ALOUD}-switch",
        help="Read a short summary when you ask by voice. Listen always works.",
    )
    if before and not on:
        speak("")  # turned off while talking
    st.session_state[READ_ALOUD] = on


def _keep_speech(chat: dict, asked: dict, heard: str | None, error: str | None) -> None:
    """A spoken question, now text: it is asked next, and answered aloud."""
    if error is not None:
        chat["messages"].append({"role": "assistant", "error": error})
        return
    text = f"{asked['text']}\n\n{heard}" if asked["text"] else heard
    st.session_state.pending = {
        "text": text,
        "files": [],
        "said": None,
        "spoken": True,
    }


def _keep_answer(
    chat: dict, asked: dict, answer: dict | None, failure: BaseException | None
) -> None:
    spoken = asked.get("spoken", False)
    chat["messages"].append({"role": "user", "text": asked["text"], "spoken": spoken})
    if answer is None:
        # Kept in the chat: a bare st.error would vanish with the rerun.
        chat["messages"].append({"role": "assistant", "error": failure.message})
        chat["conversation"] = failure.conversation_id or chat["conversation"]
        return
    if answer.get("type") == "suggestion":
        chat["messages"].append({"role": "assistant", "suggestion": answer})
        return
    message = {"role": "assistant"}
    if answer.get("type") == "answer":
        # Datalyst chose the source: say which, and keep the chat there.
        message["from"] = source_label(answer["source"])
        _settle(chat, answer["source"]["id"])
        answer = answer["answer"]
    chat["messages"].append({**message, "answer": answer})
    keep_result(answer.get("id"), answer.get("result"))
    if answer.get("conversation_id"):
        chat["conversation"] = answer["conversation_id"]
    if spoken:
        chat["say"] = spoken_answer(answer)


def _keep_files(
    chat: dict, asked: dict, result: dict | None, error: str | None
) -> None:
    """Files attached with +: they join the user's personal source, and the chat
    moves there so the question can be asked right away."""
    sent = {
        "role": "user",
        "files": [pdf.shown_name(name) for name, _ in asked["files"]],
    }
    if error is not None:
        # Kept in the chat, with what was typed: it can be copied and sent again.
        chat["messages"].append(sent)
        if asked["text"]:
            chat["messages"].append({"role": "user", "text": asked["text"]})
        chat["messages"].append({"role": "assistant", "error": error})
        return
    personal = result["source"]["id"]
    if personal != chat["source"]:
        chat = _start(personal)
    chat["messages"].append(sent)
    chat["messages"].append({"role": "assistant", "upload": result["tables"]})
    if asked["text"] or asked["said"] is not None:
        st.session_state.pending = {**asked, "files": []}


def _show_upload(tables: list[dict]) -> None:
    for table in tables:
        verb = "Updated" if table["replaced"] else "Added"
        columns = plain(", ".join(table["columns"][:8]))
        more = "…" if len(table["columns"]) > 8 else ""
        st.markdown(
            f"{verb} **{plain(table['table'])}**: {count(table['rows'], 'row')} ({columns}{more})"
        )
        for note in table.get("notes") or []:
            st.warning(plain(note))
    st.caption("Ask anything about them. Attach more files with + to combine them.")


def _chat() -> dict:
    """The chat this browser tab shows: its saved part and its new messages."""
    if "chat" not in st.session_state:
        _start(None)
    return st.session_state.chat


def _picker(sources: list[dict]) -> int | None:
    # Its own widget in each chat: a value left from the chat before would look like
    # a choice of another source, and close this one. The same goes for "Auto" once
    # the chat has a source.
    chat = _chat()
    key = f"source-{chat['number']}-{chat['settled']}"
    picked = pick_source(sources, key, chat["source"])
    return picked["id"] if picked else None


def _start(source_id: int | None) -> dict:
    number = st.session_state.get("chats_opened", 0) + 1
    st.session_state.chats_opened = number
    st.session_state.chat = {
        "number": number,
        "source": source_id,  # None: Datalyst works it out from the first question
        "settled": 0,
        "conversation": NEW_CHAT,
        "past": [],
        "messages": [],
        "asking": None,  # the message being answered
    }
    return st.session_state.chat


def _open(conversation_id: int | None) -> None:
    speak("")  # the chat being left may be talking
    if conversation_id is NEW_CHAT:
        _start(None)  # on the source the person last picked, or Auto
        return
    opened = call(lambda: client().conversation(conversation_id))
    if opened is None:
        return
    chat = _start(opened["conversation"]["source_id"])
    chat.update(conversation=conversation_id, past=opened["entries"])


def _past_entry(entry: dict) -> None:
    key = f"past-{entry['id']}"
    with _bubble("user"):
        st.markdown(written(entry["question"]))
    with _bubble("assistant"):
        if entry["status"] == "noted":
            st.write(NOTED)
        if entry.get("error"):
            show_failure(entry["error"])
        result = st.session_state.get("kept_results", {}).get(entry["id"])
        if result is not None:
            show_result(result, key)
        elif (
            entry.get("sql")
            and entry["status"] == "success"
            and st.button(
                f"Show the result ({count(entry.get('row_count') or 0, 'row')})",
                icon=":material/table_chart:",
                key=f"rerun-{entry['id']}",
            )
        ):
            result = call(lambda: client().run_sql(entry["source_id"], entry["sql"]))
            if result is not None:
                keep_result(entry["id"], result)
                st.rerun()
        answer_actions(
            {
                "id": entry["id"],
                "query": entry.get("sql"),
                "result": result,
                "trace_id": entry.get("trace_id"),
                "noted": entry["status"] == "noted",
            },
            key,
            can_promote=entry["status"] == "success",
            given=entry.get("feedback"),
        )


def _suggestions(source_id: int | None) -> None:
    # Only a nicety: without them the page is still whole.
    def saved() -> list[dict]:
        if source_id is None:
            return client().examples_anywhere(SUGGESTIONS_SHOWN)
        return client().examples(source_id)

    examples = attempt(saved)[0] or []
    if not examples:
        return
    with st.container(horizontal=True, horizontal_alignment="center"):
        for example in examples[:SUGGESTIONS_SHOWN]:
            if st.button(example["question"], key=f"suggest-{example['id']}"):
                if source_id is None:  # an example says where it belongs
                    _settle(_chat(), example["source"]["id"])
                st.session_state.pending = {
                    "text": example["question"],
                    "files": [],
                    "said": None,
                }
                st.rerun()
