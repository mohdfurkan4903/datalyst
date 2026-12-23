import sys
from collections.abc import Callable
from functools import partial
from pathlib import Path

import streamlit as st
from streamlit import runtime

if not runtime.exists():
    sys.exit("Start the web UI with: streamlit run ui/app.py")

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from ui.client import ApiError
from ui.design import LOGO, written
from ui.session import (
    is_admin,
    needs_setup,
    out_of_reach,
    restore_session,
    set_up,
    sign_in,
    signed_in,
    sync_cookie,
)
from ui.sidebar import account_menu, settings_menu, style
from ui.views import activity, ask, catalog, connect, memory, settings, sources, users


def _welcome(title: str, about: str) -> None:
    st.space("medium")
    st.image(LOGO, width=44)
    st.title(title, anchor=False)
    st.caption(about)


def login_page() -> None:
    _, middle, _ = st.columns([1, 1.2, 1])
    with middle:
        _welcome(
            "Sign in to Datalyst", "Ask questions about your data in plain English."
        )
        if notice := st.session_state.pop("login_notice", None):
            st.info(notice)
        with st.form("login"):
            email = st.text_input("Email")
            password = st.text_input("Password", type="password")
            if st.form_submit_button("Sign in", width="stretch", type="primary"):
                try:
                    sign_in(email, password)
                except ApiError as e:
                    st.error(written(e.message))
                else:
                    st.rerun()


def setup_page() -> None:
    _, middle, _ = st.columns([1, 1.2, 1])
    with middle:
        _welcome(
            "Welcome to Datalyst",
            "Create your admin account. Then choose an AI model and add your data.",
        )
        with st.form("setup"):
            name = st.text_input("Your name")
            email = st.text_input("Email")
            password = st.text_input("Password (10+ characters)", type="password")
            again = st.text_input("Password again", type="password")
            if st.form_submit_button("Create account", width="stretch", type="primary"):
                if password != again:
                    st.error("The passwords do not match.")
                    return
                try:
                    set_up(email, password, name)
                except ApiError as e:
                    st.error(written(e.message))
                else:
                    st.session_state.welcome = True
                    st.session_state.go_to_settings = True
                    st.rerun()


PAGE_PATHS = (
    "data",
    "tables",
    "memory",
    "connect",
    "people",
    "model",
    "activity",
    "advanced",
)


def _configure(layout: str) -> None:
    # Once in each run: a second layout would make the page jump on every click.
    st.set_page_config(page_title="Datalyst", page_icon=LOGO, layout=layout)


def signed_out(entry: Callable[[], None]) -> None:
    _configure("wide")
    # Streamlit keeps the side of the page that was there before signing out.
    st.html(
        '<style>[data-testid="stSidebar"], [data-testid="stElementToolbar"] '
        "{ display: none; }</style>"
    )
    # A link to a page (or a reload after the session expired) lands on the
    # sign-in form instead of "Page not found", and stays on that page after.
    st.navigation(
        [st.Page(entry, title="Sign in", default=True)]
        + [st.Page(entry, title="Sign in", url_path=path) for path in PAGE_PATHS],
        position="hidden",
    ).run()


def _page(render, title: str, icon: str, path: str) -> st.Page:
    return st.Page(render, title=title, icon=f":material/{icon}:", url_path=path)


def signed_in_app() -> None:
    # Made first, so the account stays below it and is there while a page works.
    top = st.sidebar.container()
    chat = st.Page(lambda: ask.render(top), title="Datalyst", default=True)
    data = _page(sources.render, "Data", "database", "data")
    what_happened = _page(activity.render, "Activity", "history", "activity")
    tables = _page(catalog.render, "Tables", "table", "tables")
    everyone = [
        data,
        tables,
        _page(memory.render, "Memory", "psychology", "memory"),
        _page(connect.render, "Connect AI tools", "power", "connect"),
    ]
    admins = []
    model = None
    if is_admin():
        model = _page(settings.render, "AI model", "smart_toy", "model")
        admins = [
            _page(users.render, "People", "group", "people"),
            model,
            what_happened,
            _page(settings.render_advanced, "Advanced", "tune", "advanced"),
        ]
    # Users reach their own activity from Connect AI tools: what they ask here
    # is in their chats.
    hidden = [] if is_admin() else [what_happened]
    st.session_state.pages = {"chat": chat, "data": data, "activity": what_happened}
    if model:
        st.session_state.pages["model"] = model
    page = st.navigation([chat, *everyone, *admins, *hidden], position="hidden")
    if is_admin() and st.session_state.pop("go_to_settings", False):
        st.switch_page(model)
    account_menu("chat" if page is chat else "settings")
    _configure("wide" if page is what_happened else "centered")
    style()
    if page is not chat:
        settings_menu(top, everyone, admins)
    if page is not data:
        st.session_state.pop("data_view", None)  # come back to the whole list
    if page is not tables:
        st.session_state.pop("table_view", None)
    if page.url_path != "people":
        st.session_state.pop("person_view", None)
    page.run()


def unavailable_page(error: ApiError) -> None:
    _, middle, _ = st.columns([1, 1.2, 1])
    with middle:
        _welcome("Datalyst is not available right now", "It may be restarting.")
        out_of_reach(error.message)


try:
    restore_session()
    entry = setup_page if not signed_in() and needs_setup() else login_page
except ApiError as failure:
    entry = partial(unavailable_page, failure)
sync_cookie()
if signed_in():
    signed_in_app()
else:
    signed_out(entry)
