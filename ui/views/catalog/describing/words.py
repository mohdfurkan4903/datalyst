import streamlit as st

from ui.design import written
from ui.session import attempt, call, client, voice_ready
from ui.speech import watch_microphone
from ui.views.catalog.describing.checking import count_suggested, show_not_placed
from ui.views.catalog.describing.draft import add_words

MOST_CHARACTERS = 20_000
WHAT_TO_SAY = (
    "Say what the data is about, what a row is in each table, what columns and codes "
    "mean, how tables belong together, and what your business words mean. For example: "
    "“Orders has one row per sale. Amount is in euros, with tax. Status P means paid. "
    "Revenue means paid orders only.”"
)


def ask_for_words(source_id: int, draft: dict) -> None:
    st.write(WHAT_TO_SAY)
    if voice_ready():
        _record(source_id, draft)
    else:
        st.caption(
            "To speak instead of typing, choose a provider under Advanced → Voice."
        )
    key = f"describing-words-{source_id}-{draft['version']}"
    st.session_state.setdefault(key, draft["words"])
    draft["words"] = st.text_area(
        "What you said" if voice_ready() else "In your own words",
        placeholder="Speak, or type here" if voice_ready() else "Type here",
        height=220,
        max_chars=MOST_CHARACTERS,
        key=key,
    )
    if st.button("Suggest descriptions", type="primary"):
        _suggest(source_id, draft)


def _record(source_id: int, draft: dict) -> None:
    """Each recording is added to the words, so that one can stop to think."""
    watch_microphone()
    recording = st.audio_input(
        "Speak for up to 5 minutes at a time. You can record more than once.",
        key=f"describing-recording-{source_id}-{draft['recordings']}",
    )
    if recording is None:
        return
    is_known_to_fail = recording.file_id == draft["failed"]
    if is_known_to_fail and not st.button("Try again", key="describing-hear-again"):
        return
    with st.spinner("Writing down what you said…"):
        heard, error = attempt(
            lambda: client().questions.transcribe(source_id, recording.getvalue())
        )
    if error is not None:
        draft["failed"] = recording.file_id
        st.error(written(error))
        if not is_known_to_fail:
            st.button("Try again", key="describing-hear-again")
        return
    add_words(draft, heard)
    draft["recordings"] += 1
    st.rerun()


def _suggest(source_id: int, draft: dict) -> None:
    words = draft["words"].strip()
    if not words:
        st.error("Say or type something first.")
        return
    with st.spinner("Sorting what you said… This can take half a minute."):
        suggested = call(lambda: client().catalog.suggest(source_id, words))
    if suggested is None:
        return
    if count_suggested(suggested):
        draft["suggested"] = suggested
        st.rerun()
    st.info(
        "There is nothing new to save. Say which table or column you mean, and what "
        "is in it."
    )
    show_not_placed(suggested)
