"""Ask the server for something. The functions differ in what happens when it fails."""

from collections.abc import Callable
from typing import Any, NoReturn

import streamlit as st

from ui.client import ApiError
from ui.design import written
from ui.session.person import signed_in
from ui.session.signing_in import sign_out


def attempt(action: Callable[[], Any]) -> tuple[Any, str | None]:
    """Run an API call; returns (result, None) or (None, the error message). An
    expired session signs the user out."""
    try:
        return action(), None
    except ApiError as error:
        if error.unauthorized and signed_in():
            sign_out("Your session ended. Please sign in again.")
            st.rerun()
        return None, error.message


def call(action: Callable[[], Any], success: str | None = None) -> Any:
    """The result, or None with the error on the page."""
    result, error = attempt(action)
    if error is not None:
        st.error(written(error))
        return None
    if success:
        st.toast(success)
    return result


def succeeded(action: Callable[[], Any], success: str | None = None) -> bool:
    """Run an action that returns nothing; True when the server accepted it."""
    outcome = call(lambda: action() or True, success)
    return outcome is not None


def needed(action: Callable[[], Any]) -> Any:
    """What a page can't be shown without. If it can't be loaded, say so and stop
    here: an empty page would look as if everything was deleted."""
    result, error = attempt(action)
    if error is not None:
        out_of_reach(error)
    return result


def last_known(name: str, action: Callable[[], Any]) -> Any:
    """As ``needed``, but with what it was the last time while the server is out of
    reach: a chat stays on screen, and what fails is the question asked."""
    key = f"last-{name}"
    result, error = attempt(action)
    if error is None:
        st.session_state[key] = result
    elif key not in st.session_state:
        out_of_reach(error)
    return st.session_state[key]


def out_of_reach(error: str) -> NoReturn:
    st.error(written(error))
    st.button("Try again", key="try-again")  # a click runs the page again
    st.stop()
