import streamlit as st

from ui.results import NOTED, show_answer, show_result, trace_toggle
from ui.session import (
    attempt,
    call,
    client,
    pick_source,
    succeeded,
    upload_limit_mb,
    voice_ready,
)
from ui.speech import speak, spoken_answer
from ui.traces import show_query

SUGGESTIONS_SHOWN = 3
READ_ALOUD = "read-aloud"
NEW_CHAT = None
NEW_CHAT_OPTION = 0  # chat ids start at 1


FILE_TYPES = ["csv", "tsv", "txt", "xlsx", "xlsm", "parquet", "parq", "pq"]
INPUT_HINT = (
    "Ask a question about your data, or attach CSV, Excel or Parquet files with +"
)


def render() -> None:
    st.title("Ask")
    # A source can only be chosen before the picker is drawn.
    if "switch_source" in st.session_state:
        st.session_state["ask-source"] = st.session_state.pop("switch_source")
    source = pick_source("ask-source")
    state = _state(source["id"]) if source else None
    if source and state is not None:
        _show_chat(source, state)

    pending = st.session_state.pop("pending_question", None)
    said = st.session_state.pop("pending_recording", None)
    voice = voice_ready()
    entry = st.chat_input(
        INPUT_HINT,
        accept_file="multiple",
        file_type=FILE_TYPES,
        max_upload_size=upload_limit_mb(),
        accept_audio=voice,
    )
    text = (entry.text if entry else None) or pending
    files = list(entry.files) if entry else []
    # Without voice the entry has no audio at all, and asking for it is an error.
    if entry and voice and entry.audio is not None:
        said = entry.audio.getvalue()
    if files:
        _attach(source, state, files, text, said)
    elif said is not None and source and state is not None:
        _ask_aloud(source, state, said, text)
    elif text or said is not None:
        if source is None or state is None:
            st.info("Attach a CSV, Excel or Parquet file with + to get started.")
            return
        _ask(source, state, text)


def _show_chat(source: dict, state: dict) -> None:
    _chat_bar(source["id"], state)
    st.caption(
        "Ask in plain English. Datalyst writes a read-only query, runs it and shows "
        "the result. Follow-up questions build on this chat."
    )
    if voice_ready():
        _read_aloud_switch()
    if not state["past"] and not state["messages"]:
        _suggestions(source["id"])

    for entry in state["past"]:
        _past_entry(entry)
    for index, message in enumerate(state["messages"]):
        with st.chat_message(message["role"]):
            if message.get("files"):
                st.markdown("📎 " + ", ".join(message["files"]))
            elif message["role"] == "user":
                st.markdown(("🎤 " if message.get("spoken") else "") + message["text"])
            elif message.get("upload"):
                _show_upload(message["upload"])
            elif message.get("error"):
                st.error(message["error"])
            else:
                show_answer(message["answer"], f"{source['id']}-{index}")
                _listen_button(message, f"{source['id']}-{index}")
    # After everything is drawn, once: a redraw must not say it again.
    text = state.pop("say", None)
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


def _listen_button(message: dict, key: str) -> None:
    bar = st.container(horizontal=True)
    if bar.button("🔊 Listen", key=f"listen-{key}", help="Read a short summary"):
        speak(spoken_answer(message["answer"]))
    if bar.button("Stop", key=f"stop-{key}", help="Stop reading"):
        speak("")


def _ask_aloud(source: dict, state: dict, audio: bytes, typed: str | None) -> None:
    """A spoken question: turned into text, asked, and answered aloud."""
    with st.chat_message("user"), st.spinner("Listening…"):
        heard, error = attempt(lambda: client().transcribe(source["id"], audio))
    if error is not None:
        state["messages"].append({"role": "assistant", "error": error})
        st.rerun()
    _ask(source, state, f"{typed}\n\n{heard}" if typed else heard, spoken=True)


def _ask(source: dict, state: dict, question: str, *, spoken: bool = False) -> None:
    state["messages"].append({"role": "user", "text": question, "spoken": spoken})
    with st.chat_message("user"):
        st.markdown(question)
    speak("")  # don't talk over the new question
    with st.chat_message("assistant"), st.spinner("Working on it…"):
        answer, error = attempt(
            lambda: client().ask(source["id"], question, state["conversation"])
        )
    if error is not None:
        # Kept in the chat: a bare st.error would vanish with the rerun below.
        state["messages"].append({"role": "assistant", "error": error})
    else:
        state["messages"].append({"role": "assistant", "answer": answer})
        if answer.get("conversation_id"):
            state["conversation"] = answer["conversation_id"]
            state["select"] = answer["conversation_id"]
        if spoken:
            state["say"] = spoken_answer(answer)
    st.rerun()


def _attach(
    source: dict | None,
    state: dict | None,
    files: list,
    text: str | None,
    said: bytes | None = None,
) -> None:
    """Files attached with +: they join the user's personal source, and the chat
    moves there so the question can be asked right away."""
    with st.chat_message("assistant"), st.spinner("Reading your files…"):
        result = call(
            lambda: client().attach_files([(f.name, f.getvalue()) for f in files])
        )
    if result is None:
        return
    personal = result["source"]
    if source is None or personal["id"] != source["id"]:
        st.session_state["switch_source"] = personal["name"]
        state = _state(personal["id"])
        state.update(conversation=NEW_CHAT, past=[], messages=[], select=NEW_CHAT)
    state["messages"].append({"role": "user", "files": [f.name for f in files]})
    state["messages"].append({"role": "assistant", "upload": result["tables"]})
    if text:
        st.session_state.pending_question = text
    if said is not None:
        st.session_state.pending_recording = said
    st.rerun()


def _show_upload(tables: list[dict]) -> None:
    for table in tables:
        verb = "Updated" if table["replaced"] else "Added"
        columns = ", ".join(table["columns"][:8])
        more = "…" if len(table["columns"]) > 8 else ""
        st.markdown(
            f"{verb} **{table['table']}**: {table['rows']:,} rows ({columns}{more})"
        )
    st.caption("Ask anything about them. Attach more files with + to combine them.")


def _state(source_id: int) -> dict:
    """What this browser tab shows for a source: the open chat and its new messages."""
    chats = st.session_state.setdefault("chat_state", {})
    return chats.setdefault(
        source_id, {"conversation": NEW_CHAT, "past": [], "messages": []}
    )


def _picker_key(source_id: int) -> str:
    return f"chat-picker-{source_id}"


def _chat_bar(source_id: int, state: dict) -> None:
    chats = call(lambda: client().conversations(source_id)) or []
    titles = {c["id"]: c["title"] for c in chats}
    # Not None: Streamlit reads that as "nothing chosen" and shows a blank picker.
    options = [NEW_CHAT_OPTION, *titles]
    if state["conversation"] not in titles:
        state["conversation"] = NEW_CHAT
    key = _picker_key(source_id)
    # A widget's value can only be set before it is drawn.
    if "select" in state:
        st.session_state[key] = state.pop("select") or NEW_CHAT_OPTION
    # Also after a visit to another page, where Streamlit forgets the widget.
    elif st.session_state.get(key) not in options:
        st.session_state[key] = state["conversation"] or NEW_CHAT_OPTION
    bar = st.container(horizontal=True, vertical_alignment="bottom")
    chosen = bar.selectbox(
        "Chat",
        options,
        format_func=lambda c: titles.get(c, "New chat"),
        key=key,
    )
    chosen = chosen or NEW_CHAT
    if chosen != state["conversation"]:
        _open(state, chosen)
        st.rerun()
    if chosen is not NEW_CHAT:
        with bar.popover("Delete"):
            st.write("Delete this chat? Datalyst will no longer remember it.")
            if st.button(
                "Delete chat", type="primary", key=f"delete-chat-{chosen}"
            ) and succeeded(lambda: client().delete_conversation(chosen)):
                _open(state, NEW_CHAT)
                st.rerun()


def _open(state: dict, conversation_id: int | None) -> None:
    state["conversation"] = conversation_id
    state["messages"] = []
    state["past"] = []
    if conversation_id is not None:
        opened = call(lambda: client().conversation(conversation_id))
        state["past"] = (opened or {}).get("entries", [])


def _past_entry(entry: dict) -> None:
    with st.chat_message("user"):
        st.markdown(entry["question"])
    with st.chat_message("assistant"):
        if entry["status"] == "noted":
            st.success(NOTED)
        if entry.get("error"):
            show = st.warning if entry["status"] == "declined" else st.error
            show(entry["error"])
        if entry.get("trace_id"):
            trace_toggle(entry["trace_id"], f"past-{entry['id']}")
        if not entry.get("sql"):
            return
        shown = st.session_state.setdefault("shown_results", {})
        with st.expander("Query"):
            show_query(entry["sql"])
        if entry["id"] in shown:
            show_result(shown[entry["id"]], f"past-{entry['id']}")
        elif entry["status"] == "success" and st.button(
            f"Show the result ({entry.get('row_count', 0)} rows)",
            key=f"rerun-{entry['id']}",
        ):
            result = call(lambda: client().run_sql(entry["source_id"], entry["sql"]))
            if result is not None:
                shown[entry["id"]] = result
                st.rerun()


def _suggestions(source_id: int) -> None:
    examples = call(lambda: client().examples(source_id)) or []
    if not examples:
        return
    st.caption("Try one of these")
    columns = st.columns(min(len(examples), SUGGESTIONS_SHOWN))
    for column, example in zip(columns, examples[:SUGGESTIONS_SHOWN], strict=False):
        if column.button(
            example["question"],
            key=f"suggest-{example['id']}",
            width="stretch",
        ):
            st.session_state.pending_question = example["question"]
            st.rerun()
