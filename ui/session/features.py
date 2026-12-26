import time

import streamlit as st

from ui.client import ApiError
from ui.session.server import client

SECONDS_KEPT = 60.0


# More breaks Streamlit's file boxes.
MOST_MB = 2**31 - 1


def upload_limit_mb() -> int | None:
    """The per-file upload limit; None leaves Streamlit's own default."""
    limits = _features().get("limits") or {}
    limit = limits.get("max_upload_mb")
    return None if limit is None else min(limit, MOST_MB)


def may_upload() -> bool:
    """Whether this person can add files and Google Sheets."""
    return _features().get("uploads", True)


def voice_ready() -> bool:
    """Whether questions can be spoken: an admin set up speech-to-text."""
    return bool(_features().get("voice"))


def natural_voice_ready() -> bool:
    """Whether the server reads answers aloud; otherwise the browser does."""
    return bool(_features().get("natural_voice"))


def memory_in_use() -> bool:
    return _memory().get("enabled", True)


def learns_from_chats() -> bool:
    """Whether "remember that ..." in a chat is kept."""
    return memory_in_use() and _memory().get("learn", True)


def _memory() -> dict:
    return _features().get("memory") or {}


def _features() -> dict:
    """What the admin allows, refreshed every minute; empty if unknown."""
    features, loaded_at = st.session_state.get("limits") or ({}, None)
    if loaded_at is not None and time.monotonic() - loaded_at <= SECONDS_KEPT:
        return features
    try:
        features = client().account.me()
    except ApiError:
        pass  # Out of reach for now: what was allowed before still is.
    st.session_state.limits = (features, time.monotonic())
    return features
