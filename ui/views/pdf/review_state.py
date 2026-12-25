"""The PDFs a person is checking, kept in the session until all are approved or the
window is cancelled. A review has:

- ``number``: how many there were, to give each its own widgets
- ``files``: the PDFs, with what ``reading.py`` found in them
- ``approved``: the finished files, as (name, content), in the order of ``files``
- ``about``: what the caller of ``start`` wants back with the tables
"""

from typing import NoReturn

import streamlit as st
from streamlit.errors import StreamlitAPIException

REVIEW = "pdf_review"


def start(files: list[tuple[str, bytes]], **about) -> None:
    """Have these PDFs checked. ``about`` comes back with the approved
    tables; its ``policy`` is what the AI model may see of them."""
    number = st.session_state.get("pdf_reviews", 0) + 1
    st.session_state.pdf_reviews = number
    st.session_state[REVIEW] = {
        "number": number,
        "files": [
            {"name": name, "data": content, "password": "", "pages": ""}
            for name, content in files
        ],
        "approved": [],
        "about": about,
    }


def waiting(kind: str) -> bool:
    review = current_review()
    return review is not None and review["about"].get("kind") == kind


def current_review() -> dict | None:
    return st.session_state.get(REVIEW)


def end_review() -> dict | None:
    """Forget the review; returns it, if there still was one."""
    return st.session_state.pop(REVIEW, None)


def redraw_window() -> NoReturn:
    """Only the window when it can be, or the whole page, which opens it again."""
    try:
        st.rerun(scope="fragment")
    except StreamlitAPIException:
        st.rerun()
