import os

import streamlit as st

from ui.client import DatalystClient

API_URL = os.getenv("DATALYST_UI_API_URL", "http://localhost:8000")


def client() -> DatalystClient:
    if "client" not in st.session_state:
        st.session_state.client = DatalystClient(API_URL)
    return st.session_state.client
