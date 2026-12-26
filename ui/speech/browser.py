"""Reads answers aloud: with the natural voice of the server, or else with the
browser's own.

Nothing is sent to a speech service on the internet, as answers can hold private data:
the natural voice runs beside Datalyst, and of the browser's voices one that runs on
the computer is preferred.
"""

import base64
import json
import uuid
from pathlib import Path

import streamlit as st

from ui.design import written
from ui.session import attempt, client, natural_voice_ready

_HERE = Path(__file__).parent
_READ_ALOUD = (_HERE / "read_aloud.js").read_text(encoding="utf-8")
_MICROPHONE = (_HERE / "microphone.js").read_text(encoding="utf-8")


def watch_microphone() -> None:
    """Say why when the browser can't record a question."""
    _run_in_browser(_MICROPHONE, key="watch-microphone")


def speak(text: str) -> None:
    """Say this now, instead of whatever is being said. Empty: just stop."""
    _play(text, _recording_of(text))


def preview_speaker(text: str, speaker: str) -> bool:
    """Let this speaker say it. No other voice takes over: that would mislead."""
    recording, error = attempt(lambda: client().questions.read_aloud(text, speaker))
    if error is not None:
        st.error(written(error))
        return False
    _play("This speaker can't be played in this browser.", recording)
    return True


def _play(text: str, recording: bytes) -> None:
    sound = base64.b64encode(recording).decode()
    script = _READ_ALOUD.replace('"SOUND_TO_PLAY"', json.dumps(sound))
    script = script.replace('"TEXT_TO_READ"', _as_script_text(text))
    _run_in_browser(script, key=f"speak-{uuid.uuid4().hex}")


def _recording_of(text: str) -> bytes:
    """The natural voice reading it, or nothing when the browser has to."""
    if not text or not natural_voice_ready():
        return b""
    recording, _ = attempt(lambda: client().questions.read_aloud(text))
    return recording or b""


def _as_script_text(text: str) -> str:
    # Values from a database end up inside a script: nothing in them may end it.
    return json.dumps(text).replace("<", "\\u003c").replace(">", "\\u003e")


def _run_in_browser(script: str, key: str) -> None:
    # As narrow as it is empty: it can be in a row of icons.
    with st.container(key=key, width="content"):
        st.html(f"<script>\n{script}</script>", unsafe_allow_javascript=True)
