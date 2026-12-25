import streamlit as st


def form_key(name: str) -> str:
    """The key of a form that keeps what was typed until ``clear_form``: a mistake
    should not cost the user everything they entered."""
    return f"{name}-{_times_cleared(name)}"


def clear_form(name: str) -> None:
    """Start the form over, once it was accepted: a new key means new fields."""
    st.session_state[f"form-{name}"] = _times_cleared(name) + 1


def _times_cleared(name: str) -> int:
    return st.session_state.get(f"form-{name}", 0)
