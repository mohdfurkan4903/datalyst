import logging
import os
import re
import threading
import time
import uuid
from collections.abc import Callable
from concurrent.futures import Future
from typing import Any, NoReturn

import streamlit as st

from ui.client import FALLBACK_MESSAGE, ApiError, DatalystClient
from ui.design import written

logger = logging.getLogger(__name__)

API_URL = os.getenv("DATALYST_UI_API_URL", "http://localhost:8000")
SESSION_COOKIE = "datalyst_session"
# "<user id>.<source id>": what they last asked, 0 for Auto.
SOURCE_COOKIE = "datalyst_source"
A_YEAR = 365 * 24 * 3600
TOKEN_SHAPE = re.compile(r"[A-Za-z0-9._-]*")


def client() -> DatalystClient:
    if "client" not in st.session_state:
        st.session_state.client = DatalystClient(API_URL)
    return st.session_state.client


def signed_in() -> bool:
    return bool(st.session_state.get("user"))


def is_admin() -> bool:
    return bool(st.session_state.get("admin"))


def current_user() -> dict:
    return st.session_state.get("user") or {}


LIMITS_MAX_AGE = 60.0


def _features() -> dict:
    """What the admin allows, refreshed every minute; empty if unknown."""
    cached = st.session_state.get("limits")
    if cached is None or time.monotonic() - cached[1] > LIMITS_MAX_AGE:
        try:
            features = client().account.me()
        except ApiError:
            # Out of reach for now: what was allowed before still is.
            features = cached[0] if cached else {}
        cached = (features, time.monotonic())
        st.session_state.limits = cached
    return cached[0]


def upload_limit_mb() -> int | None:
    """The per-file upload limit; None leaves Streamlit's own default."""
    return (_features().get("limits") or {}).get("max_upload_mb")


def voice_ready() -> bool:
    """Whether questions can be spoken: an admin set up speech-to-text."""
    return bool(_features().get("voice"))


def sign_in(email: str, password: str) -> None:
    data = client().account.login(email, password)
    me = client().account.me()
    st.session_state.user = data["user"]
    st.session_state.admin = me["admin"]
    st.session_state.cookie = (data["access_token"], data["expires_in"])


def set_up(email: str, password: str, name: str) -> None:
    data = client().account.set_up(email, password, name)
    st.session_state.user = data["user"]
    st.session_state.admin = True
    st.session_state.cookie = (data["access_token"], data["expires_in"])


def needs_setup() -> bool:
    """Raises ApiError when the server can't say."""
    return bool(client().account.setup_status().get("needs_setup"))


def sign_out(notice: str | None = None) -> None:
    """Forget the session. ``notice`` is shown on the sign-in page that follows."""
    # The browser cookie is cleared by script, but st.context.cookies keeps the
    # value from page load until the page reloads; remember it so it is not
    # used to sign the same person back in.
    ended = st.context.cookies.get(SESSION_COOKIE)
    for key in list(st.session_state.keys()):
        del st.session_state[key]
    st.session_state.cookie = ("", 0)
    st.session_state.ended_token = ended
    if notice:
        st.session_state.login_notice = notice


def restore_session() -> None:
    """Sign in again with the browser's cookie, after a reload. Raises ApiError when
    the server can't say whether it is still good: an outage signs nobody out."""
    if signed_in():
        return
    token = st.context.cookies.get(SESSION_COOKIE)
    if (
        not token
        or token == st.session_state.get("ended_token")
        or st.session_state.get("cookie") == ("", 0)
    ):
        return
    account = client().account
    account.use_token(token)
    try:
        me = account.me()
    except ApiError as e:
        account.use_token(None)
        if e.status not in (401, 403):
            raise
        st.session_state.cookie = ("", 0)
        return
    st.session_state.user = me["user"]
    st.session_state.admin = me["admin"]


def sync_cookie() -> None:
    pending = st.session_state.pop("cookie", None)
    if pending is not None:
        _set_cookie(SESSION_COOKIE, *pending)
    if chosen := st.session_state.pop("source_cookie", None):
        _set_cookie(SOURCE_COOKIE, chosen, A_YEAR)


def _set_cookie(name: str, value: str, max_age: float) -> None:
    if not TOKEN_SHAPE.fullmatch(value):
        return
    with st.container(key=f"cookie-{uuid.uuid4().hex}"):
        st.html(
            "<script>document.cookie = "
            f"'{name}={value}; Max-Age={int(max_age)}; Path=/; SameSite=Strict'"
            " + (location.protocol === 'https:' ? '; Secure' : '');</script>",
            unsafe_allow_javascript=True,
        )


def attempt(action: Callable[[], Any]) -> tuple[Any, str | None]:
    """Run an API call; returns (result, None) or (None, the error message). An
    expired session signs the user out."""
    try:
        return action(), None
    except ApiError as e:
        if e.unauthorized and signed_in():
            sign_out("Your session ended. Please sign in again.")
            st.rerun()
        return None, e.message


def in_background(action: Callable[[], Any]) -> Future:
    """Start something slow that must outlive this run: anything the user clicks or
    sends meanwhile stops the run. ``action`` may not use Streamlit. What goes wrong
    is always an ApiError."""
    future: Future = Future()

    def work() -> None:
        try:
            future.set_result(action())
        except ApiError as e:
            future.set_exception(e)
        except Exception:
            logger.exception("A request to the server failed")
            future.set_exception(ApiError(0, FALLBACK_MESSAGE))

    threading.Thread(target=work, daemon=True).start()
    return future


def call(action: Callable[[], Any], success: str | None = None) -> Any:
    result, error = attempt(action)
    if error is not None:
        st.error(written(error))
        return None
    if success:
        st.toast(success)
    return result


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
    result, error = attempt(action)
    if error is None:
        st.session_state[f"last-{name}"] = result
    elif f"last-{name}" in st.session_state:
        return st.session_state[f"last-{name}"]
    else:
        out_of_reach(error)
    return result


def out_of_reach(error: str) -> NoReturn:
    st.error(written(error))
    st.button("Try again", key="try-again")  # a click runs the page again
    st.stop()


def succeeded(action: Callable[[], Any], success: str | None = None) -> bool:
    """Run an action that returns nothing; True when the server accepted it."""
    outcome = call(lambda: action() or True, success)
    return outcome is not None


def form_key(name: str) -> str:
    """The key of a form that keeps what was typed until ``clear_form``: a mistake
    should not cost the user everything they entered."""
    return f"{name}-{st.session_state.get(f'form-{name}', 0)}"


def clear_form(name: str) -> None:
    """Start the form over, once it was accepted: a new key means new fields."""
    st.session_state[f"form-{name}"] = st.session_state.get(f"form-{name}", 0) + 1


def user_names() -> dict[int, str]:
    """Who each user id is, for the pages where admins see everyone's rows."""
    return {u["id"]: u["name"] or u["email"] for u in needed(client().users.all)}


def source_label(source: dict) -> str:
    """How a source is named on screen: the personal upload source reads nicely."""
    me = current_user().get("id")
    if source["kind"] == "files" and source["name"] == f"uploads-{me}":
        return "My uploads"
    return source["name"]


AUTO = ""  # in the picker: Datalyst works out the source. No source has this name.


def last_picked(sources: list[dict]) -> str | None:
    """The name of the source this person last picked, also before a refresh."""
    if "active_source" in st.session_state:
        return st.session_state.active_source
    user, _, picked = str(st.context.cookies.get(SOURCE_COOKIE)).partition(".")
    if user != str(current_user().get("id")):
        return None  # someone else's, who used this browser before
    return next((s["name"] for s in sources if str(s["id"]) == picked), None)


def pick_source(sources: list[dict], key: str, current: int | None) -> dict | None:
    """Which of ``sources`` (not empty) to ask; None leaves it to Datalyst, which is
    offered when there are several. ``current`` is chosen at first."""
    names = [s["name"] for s in sources]
    options = [AUTO, *names] if len(names) > 1 else names
    labels = {AUTO: "Auto", **{s["name"]: source_label(s) for s in sources}}
    # Also after a visit to another page, where Streamlit forgets the widget.
    if st.session_state.get(key) not in options:
        wanted = next((s["name"] for s in sources if s["id"] == current), None)
        if wanted is None:
            wanted = last_picked(sources)
        st.session_state[key] = wanted if wanted in options else options[0]

    def remember() -> None:
        # Only what the person picked: not the source Datalyst chose for a chat.
        name = st.session_state[key]
        st.session_state.active_source = name
        picked = next((s["id"] for s in sources if s["name"] == name), 0)
        st.session_state.source_cookie = f"{current_user().get('id')}.{picked}"

    chosen = st.selectbox(
        "Data source",
        options,
        key=key,
        format_func=labels.get,
        on_change=remember,
        label_visibility="collapsed",
        width=260,
        help="The data to ask about. Auto finds the right source for you."
        if len(names) > 1
        else "The data to ask about",
    )
    return next((s for s in sources if s["name"] == chosen), None)


def page_link(name: str, label: str, icon: str | None = None) -> None:
    """A link to another page of the app, by the name app.py gave it."""
    page = st.session_state.get("pages", {}).get(name)
    if page is not None:
        st.page_link(page, label=label, icon=icon)
