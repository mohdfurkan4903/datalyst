import streamlit as st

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
    is_admin,
    last_known,
    needed,
    page_link,
    pick_source,
    succeeded,
    upload_limit_mb,
    voice_ready,
)
from ui.sidebar import CHATS_MOST, chat_list, close_on_phone
from ui.speech import speak, spoken_answer
from ui.views.settings import model_ready

SUGGESTIONS_SHOWN = 3
READ_ALOUD = "read-aloud"
NEW_CHAT = None

FILE_TYPES = ["csv", "tsv", "txt", "xlsx", "xlsm", "parquet", "parq", "pq"]
INPUT_HINT = "Ask, or attach a file with +"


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

    pending = st.session_state.pop("pending", None)
    chat = _chat()
    if not (chat["past"] or chat["messages"] or pending):
        _home(sources)
        return

    source = _top_bar(sources)
    if source and _chat()["source"] != source["id"]:
        # Another source was picked: that is another chat.
        _start(source["id"])
        if not pending:
            st.rerun()
    chat = _chat()
    _show_chat(chat)
    entry = _question_box()
    if entry:
        pending = entry
    if pending:
        _handle(source, chat, pending)


def _home(sources: list[dict]) -> None:
    """A new chat: one box, and what it will ask."""
    st.space("large")
    st.title("What do you want to know?", text_alignment="center", anchor=False)
    with st.container():  # inside a container the box stays here, not at the bottom
        entry = _question_box()
    if entry:
        # Drawn again as a chat, with the box at the bottom, before asking.
        st.session_state.pending = entry
        st.rerun()
    if not sources:
        _no_sources()
        return
    with st.container(horizontal=True, horizontal_alignment="center"):
        source = _picker(sources)
    _chat()["source"] = source["id"]
    _suggestions(source["id"])


def _no_sources() -> None:
    if not is_admin():
        nothing_yet(
            "Attach a CSV, Excel or Parquet file to start, or ask an admin for access "
            "to a data source."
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


def _question_box() -> dict | None:
    """What was asked: typed, spoken, attached, or a mix of them."""
    voice = voice_ready()
    entry = st.chat_input(
        INPUT_HINT,
        accept_file="multiple",
        file_type=FILE_TYPES,
        max_upload_size=upload_limit_mb(),
        accept_audio=voice,
    )
    if not entry:
        return None
    # Without voice the entry has no audio at all, and asking for it is an error.
    said = entry.audio.getvalue() if voice and entry.audio is not None else None
    files = [(f.name, f.getvalue()) for f in entry.files]
    return {"text": entry.text or None, "files": files, "said": said}


def _handle(source: dict | None, chat: dict, asked: dict) -> None:
    if asked["files"]:
        _attach(source, chat, asked)
    elif source is None:
        st.info("Attach a CSV, Excel or Parquet file with + to get started.")
    elif asked["said"] is not None:
        _ask_aloud(source, chat, asked["said"], asked["text"])
    elif asked["text"]:
        _ask(source, chat, asked["text"])


def _top_bar(sources: list[dict]) -> dict | None:
    if not sources:
        return None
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
            ):
                if voice:
                    _read_aloud_switch()
                if saved is not NEW_CHAT:
                    _delete(saved)
    return source


def _delete(conversation_id: int) -> None:
    st.write("Delete this chat? Datalyst will no longer remember it.")
    if st.button(
        "Delete chat", type="primary", key=f"delete-chat-{conversation_id}"
    ) and succeeded(lambda: client().delete_conversation(conversation_id)):
        st.session_state.open_chat = NEW_CHAT
        st.rerun()


def _bubble(role: str):
    return st.chat_message(role, avatar=LOGO if role == "assistant" else None)


def _show_chat(chat: dict) -> None:
    for entry in chat["past"]:
        _past_entry(entry)
    for index, message in enumerate(chat["messages"]):
        with _bubble(message["role"]):
            if message.get("files"):
                st.markdown(
                    ":material/attach_file: " + written(", ".join(message["files"]))
                )
            elif message["role"] == "user":
                spoken = ":material/mic: " if message.get("spoken") else ""
                st.markdown(spoken + written(message["text"]))
            elif message.get("upload"):
                _show_upload(message["upload"])
            elif message.get("error"):
                st.error(written(message["error"]))
            else:
                show_answer(message["answer"], f"{chat['source']}-{index}")
    # After everything is drawn, once: a redraw must not say it again.
    text = chat.pop("say", None)
    if text is not None and _reads_aloud():
        speak(text)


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


def _ask_aloud(source: dict, chat: dict, audio: bytes, typed: str | None) -> None:
    """A spoken question: turned into text, asked, and answered aloud."""
    with _bubble("user"), st.spinner("Listening…"):
        heard, error = attempt(lambda: client().transcribe(source["id"], audio))
    if error is not None:
        chat["messages"].append({"role": "assistant", "error": error})
        st.rerun()
    _ask(source, chat, f"{typed}\n\n{heard}" if typed else heard, spoken=True)


def _ask(source: dict, chat: dict, question: str, *, spoken: bool = False) -> None:
    chat["messages"].append({"role": "user", "text": question, "spoken": spoken})
    with _bubble("user"):
        st.markdown(written(question))
    speak("")  # don't talk over the new question
    with _bubble("assistant"), st.spinner("Working on it…"):
        answer, error = attempt(
            lambda: client().ask(source["id"], question, chat["conversation"])
        )
    if error is not None:
        # Kept in the chat: a bare st.error would vanish with the rerun below.
        chat["messages"].append({"role": "assistant", "error": error})
    else:
        chat["messages"].append({"role": "assistant", "answer": answer})
        keep_result(answer.get("id"), answer.get("result"))
        if answer.get("conversation_id"):
            chat["conversation"] = answer["conversation_id"]
        if spoken:
            chat["say"] = spoken_answer(answer)
    st.rerun()


def _attach(source: dict | None, chat: dict, asked: dict) -> None:
    """Files attached with +: they join the user's personal source, and the chat
    moves there so the question can be asked right away."""
    with _bubble("assistant"), st.spinner("Reading your files…"):
        result, error = attempt(lambda: client().attach_files(asked["files"]))
    if error is not None:
        # Kept in the chat, with what was typed: it can be copied and sent again.
        chat["messages"].append(
            {"role": "user", "files": [f[0] for f in asked["files"]]}
        )
        if asked["text"]:
            chat["messages"].append({"role": "user", "text": asked["text"]})
        chat["messages"].append({"role": "assistant", "error": error})
        st.rerun()
    personal = result["source"]
    if source is None or personal["id"] != source["id"]:
        chat = _start(personal["id"])
    chat["messages"].append({"role": "user", "files": [f[0] for f in asked["files"]]})
    chat["messages"].append({"role": "assistant", "upload": result["tables"]})
    if asked["text"] or asked["said"] is not None:
        st.session_state.pending = {**asked, "files": []}
    st.rerun()


def _show_upload(tables: list[dict]) -> None:
    for table in tables:
        verb = "Updated" if table["replaced"] else "Added"
        columns = plain(", ".join(table["columns"][:8]))
        more = "…" if len(table["columns"]) > 8 else ""
        st.markdown(
            f"{verb} **{plain(table['table'])}**: {count(table['rows'], 'row')} ({columns}{more})"
        )
    st.caption("Ask anything about them. Attach more files with + to combine them.")


def _chat() -> dict:
    """The chat this browser tab shows: its saved part and its new messages."""
    if "chat" not in st.session_state:
        _start(None)
    return st.session_state.chat


def _picker(sources: list[dict]) -> dict:
    # Its own widget in each chat: a value left from the chat before would look like
    # a choice of another source, and close this one.
    chat = _chat()
    return pick_source(sources, f"source-{chat['number']}", chat["source"])


def _start(source_id: int | None) -> dict:
    number = st.session_state.get("chats_opened", 0) + 1
    st.session_state.chats_opened = number
    st.session_state.chat = {
        "number": number,
        "source": source_id,
        "conversation": NEW_CHAT,
        "past": [],
        "messages": [],
    }
    return st.session_state.chat


def _open(conversation_id: int | None) -> None:
    speak("")  # the chat being left may be talking
    if conversation_id is NEW_CHAT:
        _start(_chat()["source"])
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


def _suggestions(source_id: int) -> None:
    # Only a nicety: without them the page is still whole.
    examples = attempt(lambda: client().examples(source_id))[0] or []
    if not examples:
        return
    with st.container(horizontal=True, horizontal_alignment="center"):
        for example in examples[:SUGGESTIONS_SHOWN]:
            if st.button(example["question"], key=f"suggest-{example['id']}"):
                st.session_state.pending = {
                    "text": example["question"],
                    "files": [],
                    "said": None,
                }
                st.rerun()
