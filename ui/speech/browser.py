"""Reads answers aloud with the browser's own voice.

Nothing is sent to a speech service: the browser speaks, and a voice that runs on
the computer is preferred, as answers can hold private data.
"""

import json
import uuid
from pathlib import Path

import streamlit as st

_HERE = Path(__file__).parent
_READ_ALOUD = (_HERE / "read_aloud.js").read_text(encoding="utf-8")
_MICROPHONE = (_HERE / "microphone.js").read_text(encoding="utf-8")


def watch_microphone() -> None:
    """Say why when the browser can't record a question."""
    _run_in_browser(_MICROPHONE, key="watch-microphone")


def speak(text: str) -> None:
    """Say this now, instead of whatever is being said. Empty: just stop."""
    script = _READ_ALOUD.replace('"TEXT_TO_READ"', _as_script_text(text))
    _run_in_browser(script, key=f"speak-{uuid.uuid4().hex}")


def _as_script_text(text: str) -> str:
    # Values from a database end up inside a script: nothing in them may end it.
    return json.dumps(text).replace("<", "\\u003c").replace(">", "\\u003e")


def _run_in_browser(script: str, key: str) -> None:
    # As narrow as it is empty: it can be in a row of icons.
    with st.container(key=key, width="content"):
        st.html(f"<script>\n{script}</script>", unsafe_allow_javascript=True)
