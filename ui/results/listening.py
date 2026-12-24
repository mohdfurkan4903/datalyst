import streamlit as st

from ui.speech import speak, spoken_answer


def listen_button(answer: dict, key: str) -> None:
    if st.button(
        "Listen",
        icon=":material/volume_up:",
        key=f"listen-{key}",
        help="Listen to a short summary",
        type="tertiary",
    ):
        st.session_state.listening = key
        speak(spoken_answer(answer))
    if st.session_state.pop("stop_listening", False):
        speak("")
    if st.session_state.get("listening") == key:
        st.button(
            "Stop",
            icon=":material/stop_circle:",
            key=f"stop-{key}",
            help="Stop reading",
            type="tertiary",
            on_click=_stop_listening,
        )


def _stop_listening() -> None:
    st.session_state.listening = None
    st.session_state.stop_listening = True
