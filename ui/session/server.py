import os

import streamlit as st

from ui.client import DatalystClient

API_URL = os.getenv("DATALYST_UI_API_URL", "http://localhost:8000")


def client() -> DatalystClient:
    if "client" not in st.session_state:
        st.session_state.client = DatalystClient(API_URL, address=_address())
    return st.session_state.client


def _address() -> str | None:
    """Where the browser is: the last one listed is what our own proxy saw."""
    forwarded = st.context.headers.get("X-Forwarded-For")
    if forwarded:
        return forwarded.split(",")[-1].strip()
    return st.context.ip_address
