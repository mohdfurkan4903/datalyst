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
from ui.session import SESSION_COOKIE, attempt, client, natural_voice_ready

_HERE = Path(__file__).parent
_STREAMED_SOUND = (_HERE / "streamed_sound.js").read_text(encoding="utf-8")
_READ_ALOUD = (_HERE / "read_aloud.js").read_text(encoding="utf-8")
_MICROPHONE = (_HERE / "microphone.js").read_text(encoding="utf-8")


def watch_microphone() -> None:
    """Say why when the browser can't record a question."""
    _run_in_browser(_MICROPHONE, key="watch-microphone")


def speak(text: str) -> None:
    """Say this now, instead of whatever is being said. Empty: just stop."""
    _play(text, _sound_address(text))


def preview_speaker(text: str, speaker: str) -> bool:
    """Let this speaker say it. No other voice takes over: that would mislead."""
    recording, error = attempt(lambda: client().questions.read_aloud(text, speaker))
    if error is not None:
        st.error(written(error))
        return False
    _play("This speaker can't be played in this browser.", _as_address(recording))
    return True


def _sound_address(text: str) -> str:
    """Where the browser gets the natural voice, or "" when it has to read itself."""
    if not text or not natural_voice_ready():
        return ""
    # A proxy sends /api to the server, so the browser can play the first words while
    # the rest is still being read. Without one, only the web app can reach the server.
    if "X-Forwarded-Proto" in st.context.headers:
        return "/api/read-aloud"
    recording, _ = attempt(lambda: client().questions.read_aloud(text))
    return _as_address(recording) if recording else ""


def _as_address(recording: bytes) -> str:
    return f"data:audio/wav;base64,{base64.b64encode(recording).decode()}"


def _play(text: str, address: str) -> None:
    script = _READ_ALOUD.replace('"SOUND_ADDRESS"', json.dumps(address))
    script = script.replace("SESSION_COOKIE", SESSION_COOKIE)
    turn = uuid.uuid4().hex
    script = script.replace("THIS_TURN", turn)
    script = script.replace('"TEXT_TO_READ"', _as_script_text(text))
    _run_in_browser(_STREAMED_SOUND + script, key=f"speak-{turn}")


def _as_script_text(text: str) -> str:
    # Values from a database end up inside a script: nothing in them may end it.
    return json.dumps(text).replace("<", "\\u003c").replace(">", "\\u003e")


def _run_in_browser(script: str, key: str) -> None:
    # As narrow as it is empty: it can be in a row of icons.
    with st.container(key=key, width="content"):
        st.html(f"<script>\n{script}</script>", unsafe_allow_javascript=True)
