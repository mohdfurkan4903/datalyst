import streamlit as st

from ui.client import ApiError
from ui.session.cookies import (
    is_removing_session_token,
    keep_session_token,
    remove_session_token,
    session_token,
)
from ui.session.person import signed_in
from ui.session.server import client


def sign_in(email: str, password: str) -> None:
    login = client().account.login(email, password)
    me = client().account.me()
    _remember_person(login["user"], me["admin"])
    keep_session_token(login["access_token"], login["expires_in"])


def set_up(email: str, password: str, name: str) -> None:
    """Create the first account, which is an admin, and sign in with it."""
    login = client().account.set_up(email, password, name)
    _remember_person(login["user"], is_admin=True)
    keep_session_token(login["access_token"], login["expires_in"])


def needs_setup() -> bool:
    """Raises ApiError when the server can't say."""
    return bool(client().account.setup_status().get("needs_setup"))


def restore_session() -> None:
    """Sign in again with the browser's cookie, after a reload. Raises ApiError when
    the server can't say whether it is still good: an outage signs nobody out."""
    token = session_token()
    if signed_in() or not token or _has_ended(token):
        return
    account = client().account
    account.use_token(token)
    try:
        me = account.me()
    except ApiError as error:
        account.use_token(None)
        if error.status not in (401, 403):
            raise
        remove_session_token()
        st.session_state.login_notice = "Your session ended. Sign in again."
        return
    _remember_person(me["user"], me["admin"])


def end_session() -> None:
    """Sign out at the server too, which ends it in every tab. The person is signed
    out here even when the server can't be reached."""
    try:
        client().account.logout()
    except ApiError:
        pass
    sign_out()


def sign_out(notice: str | None = None) -> None:
    """Forget the session. ``notice`` is shown on the sign-in page that follows."""
    # The browser cookie is cleared by script, but st.context.cookies keeps the
    # value from page load until the page reloads; remember it so it is not
    # used to sign the same person back in.
    ended_token = session_token()
    for key in list(st.session_state.keys()):
        del st.session_state[key]
    remove_session_token()
    st.session_state.ended_token = ended_token
    if notice:
        st.session_state.login_notice = notice


def _remember_person(user: dict, is_admin: bool) -> None:
    st.session_state.user = user
    st.session_state.admin = is_admin


def _has_ended(token: str) -> bool:
    was_signed_out = token == st.session_state.get("ended_token")
    return was_signed_out or is_removing_session_token()
