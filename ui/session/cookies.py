"""What the browser remembers. A script in the page writes cookies, so what is to be
written waits in the session until ``sync_cookie`` draws that script. The values
read here are those from when the page was loaded."""

import re
import uuid

import streamlit as st

SESSION_COOKIE = "datalyst_session"
# "<user id>.<source id>": what they last asked, 0 for Auto.
SOURCE_COOKIE = "datalyst_source"
A_YEAR = 365 * 24 * 3600
NO_SESSION = ("", 0)  # an empty value that ends at once removes the cookie
SAFE_VALUE = re.compile(r"[A-Za-z0-9._-]*")


def session_token() -> str | None:
    return st.context.cookies.get(SESSION_COOKIE)


def keep_session_token(token: str, seconds: float) -> None:
    st.session_state.cookie = (token, seconds)


def remove_session_token() -> None:
    st.session_state.cookie = NO_SESSION


def is_removing_session_token() -> bool:
    return st.session_state.get("cookie") == NO_SESSION


def last_source_id(user_id: int | None) -> str | None:
    """The source this user last asked, as text; None for someone else's cookie, who
    used this browser before."""
    cookie = str(st.context.cookies.get(SOURCE_COOKIE))
    owner_id, _, source_id = cookie.partition(".")
    return source_id if owner_id == str(user_id) else None


def keep_last_source_id(user_id: int | None, source_id: int) -> None:
    st.session_state.source_cookie = f"{user_id}.{source_id}"


def sync_cookie() -> None:
    # Always in one place: something more on the page now and then would move all
    # that follows, and what was there would stay, faded, while the page works.
    with st.container():
        session_cookie = st.session_state.pop("cookie", None)
        if session_cookie is not None:
            token, seconds = session_cookie
            _set_cookie(SESSION_COOKIE, token, seconds)
        source_cookie = st.session_state.pop("source_cookie", None)
        if source_cookie:
            _set_cookie(SOURCE_COOKIE, source_cookie, A_YEAR)


def _set_cookie(name: str, value: str, max_age: float) -> None:
    if not SAFE_VALUE.fullmatch(value):
        return
    with st.container(key=f"cookie-{uuid.uuid4().hex}"):
        st.html(
            "<script>document.cookie = "
            f"'{name}={value}; Max-Age={int(max_age)}; Path=/; SameSite=Strict'"
            " + (location.protocol === 'https:' ? '; Secure' : '');</script>",
            unsafe_allow_javascript=True,
        )
