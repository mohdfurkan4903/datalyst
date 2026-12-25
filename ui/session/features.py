import time

import streamlit as st

from ui.client import ApiError
from ui.session.server import client

SECONDS_KEPT = 60.0


def upload_limit_mb() -> int | None:
    """The per-file upload limit; None leaves Streamlit's own default."""
    limits = _features().get("limits") or {}
    return limits.get("max_upload_mb")


def voice_ready() -> bool:
    """Whether questions can be spoken: an admin set up speech-to-text."""
    return bool(_features().get("voice"))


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
