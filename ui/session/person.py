import streamlit as st


def signed_in() -> bool:
    return bool(st.session_state.get("user"))


def is_admin() -> bool:
    return bool(st.session_state.get("admin"))


def current_user() -> dict:
    return st.session_state.get("user") or {}
