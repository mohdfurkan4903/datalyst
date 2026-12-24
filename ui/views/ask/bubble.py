import streamlit as st
from streamlit.delta_generator import DeltaGenerator

from ui.design import LOGO, written


def bubble(role: str) -> DeltaGenerator:
    """Where a message of the ``user`` or the ``assistant`` is drawn."""
    return st.chat_message(role, avatar=LOGO if role == "assistant" else None)


def show_question(text: str, spoken: bool | None) -> None:
    microphone = ":material/mic: " if spoken else ""
    st.markdown(microphone + written(text))
