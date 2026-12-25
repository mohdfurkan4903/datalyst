import streamlit as st

WHO = {True: "Everyone", False: "Only some people"}


def who_can_use(key: str) -> bool:
    """For an admin who adds data: whether everyone may use it."""
    return st.radio(
        "Who can use it",
        list(WHO),
        format_func=WHO.get,
        captions=["", "You choose them once it is added"],
        horizontal=True,
        key=key,
    )
