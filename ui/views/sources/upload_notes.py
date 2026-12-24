"""What the server noticed in new files, such as a skipped sheet. The page is drawn
again after an upload, so the notes wait for that."""

import streamlit as st

from ui.design import written


def keep_upload_notes(notes: list[str] | None) -> None:
    st.session_state.upload_notes = notes


def show_upload_notes() -> None:
    for note in st.session_state.pop("upload_notes", None) or []:
        st.warning(written(note))
