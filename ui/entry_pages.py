"""What someone sees who is not signed in."""

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from functools import partial

import streamlit as st

from ui.client import ApiError
from ui.design import LOGO, written
from ui.session import attempt, client, needs_setup, out_of_reach, set_up, sign_in
from ui.views.answers_in_words import AT_SETUP, LABEL, NAME


def choose_entry_page() -> Callable[[], None]:
    """Where to go in. Raises ApiError when the server can't say."""
    return setup_page if needs_setup() else login_page


def login_page() -> None:
    with _welcome(
        "Sign in to Datalyst", "Ask questions about your data in plain English."
    ):
        if notice := st.session_state.pop("login_notice", None):
            st.info(notice)
        with st.form("login"):
            email = st.text_input("Email")
            password = st.text_input("Password", type="password")
            if not _submitted("Sign in"):
                return
            if not email.strip() or not password:
                st.error("Enter your email and password.")
            elif _accepted(lambda: sign_in(email, password)):
                st.rerun()


def setup_page() -> None:
    with (
        _welcome(
            "Welcome to Datalyst",
            "Create your admin account. Then choose an AI model and add your data.",
        ),
        st.form("setup"),
    ):
        name = st.text_input("Your name")
        email = st.text_input("Email")
        password = st.text_input("Password (10+ characters)", type="password")
        again = st.text_input("Password again", type="password")
        in_words = st.toggle(LABEL, value=True)
        st.caption(AT_SETUP)
        if not _submitted("Create account"):
            return
        if password != again:
            st.error("The passwords do not match.")
        elif _accepted(lambda: set_up(email, password, name)):
            st.session_state.welcome = True
            if not in_words:
                _turn_answers_in_words_off()
            st.session_state.go_to_settings = True
            st.rerun()


def _turn_answers_in_words_off() -> None:
    _, error = attempt(lambda: client().settings.update({NAME: False}, []))
    if error is not None:
        st.session_state.setup_problem = (
            f"“{LABEL}” could not be turned off: {error} Turn it off under **Answers** "
            "before you add data."
        )


def unavailable_page(error: ApiError) -> Callable[[], None]:
    return partial(_show_unavailable, error)


def _show_unavailable(error: ApiError) -> None:
    with _welcome("Datalyst is not available right now", "It may be restarting."):
        out_of_reach(error.message)


@contextmanager
def _welcome(title: str, about: str) -> Iterator[None]:
    """The middle of the page, under the logo and a greeting."""
    _, middle, _ = st.columns([1, 1.2, 1])
    with middle:
        st.space("medium")
        st.image(LOGO, width=44)
        st.title(title, anchor=False)
        st.caption(about)
        yield


def _submitted(label: str) -> bool:
    return st.form_submit_button(label, width="stretch", type="primary")


def _accepted(action: Callable[[], None]) -> bool:
    """Whether the server accepted it; if not, its reason is shown."""
    try:
        action()
    except ApiError as error:
        # Not ``call``: a wrong password is no session that ended.
        st.error(written(error.message))
        return False
    return True
