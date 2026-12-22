import sys
from pathlib import Path

import streamlit as st
from streamlit import runtime

if not runtime.exists():
    sys.exit("Start the web UI with: streamlit run ui/app.py")

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from ui.client import ApiError
from ui.session import (
    client,
    current_user,
    is_admin,
    needs_setup,
    restore_session,
    set_up,
    sign_in,
    sign_out,
    signed_in,
    sync_cookie,
)
from ui.views import (
    ask,
    connect,
    history,
    memory,
    my_files,
    settings,
    sources,
    traces,
    users,
)

st.set_page_config(page_title="Datalyst", page_icon="📊", layout="wide")
restore_session()
sync_cookie()


def login_page() -> None:
    _, middle, _ = st.columns([1, 1.2, 1])
    with middle:
        st.title("Datalyst")
        st.caption("Ask your data questions in plain English.")
        if notice := st.session_state.pop("login_notice", None):
            st.info(notice)
        with st.form("login"):
            email = st.text_input("Email")
            password = st.text_input("Password", type="password")
            if st.form_submit_button("Sign in", width="stretch", type="primary"):
                try:
                    sign_in(email, password)
                except ApiError as e:
                    st.error(e.message)
                else:
                    st.rerun()


def setup_page() -> None:
    _, middle, _ = st.columns([1, 1.2, 1])
    with middle:
        st.title("Welcome to Datalyst")
        st.caption("Create the admin account. Everything else is set up from here.")
        with st.form("setup"):
            name = st.text_input("Your name")
            email = st.text_input("Email")
            password = st.text_input("Password (10+ characters)", type="password")
            again = st.text_input("Password again", type="password")
            if st.form_submit_button(
                "Create admin account", width="stretch", type="primary"
            ):
                if password != again:
                    st.error("The passwords do not match.")
                    return
                try:
                    set_up(email, password, name)
                except ApiError as e:
                    st.error(e.message)
                else:
                    st.session_state.welcome = True
                    st.session_state.go_to_settings = True
                    st.rerun()


def account_menu() -> None:
    user = current_user()
    role = users.ROLES.get(user.get("role"), user.get("role"))
    with st.sidebar:
        st.caption(f"{user.get('name') or user.get('email')} · {role}")
        with (
            st.popover("Change password", width="stretch"),
            st.form("password", clear_on_submit=True),
        ):
            current = st.text_input("Current password", type="password")
            new = st.text_input("New password (10+ characters)", type="password")
            again = st.text_input("New password again", type="password")
            if st.form_submit_button("Change password"):
                if new != again:
                    st.error("The new passwords do not match.")
                else:
                    try:
                        client().change_password(current, new)
                    except ApiError as e:
                        st.error(e.message)
                    else:
                        sign_out("Password changed. Sign in with the new password.")
                        st.rerun()
        if st.button("Sign out", width="stretch"):
            sign_out()
            st.rerun()


PAGE_PATHS = (
    "history",
    "traces",
    "connect",
    "memory",
    "files",
    "settings",
    "sources",
    "users",
)

if not signed_in():
    entry = setup_page if needs_setup() else login_page
    # A link to a page (or a reload after the session expired) lands on the
    # sign-in form instead of "Page not found", and stays on that page after.
    st.navigation(
        [st.Page(entry, title="Sign in", icon="🔑", default=True)]
        + [st.Page(entry, title="Sign in", url_path=path) for path in PAGE_PATHS],
        position="hidden",
    ).run()
else:
    pages = [
        st.Page(ask.render, title="Ask", icon="💬", default=True),
        st.Page(history.render, title="History", icon="🕘", url_path="history"),
        st.Page(traces.render, title="Traces", icon="🔎", url_path="traces"),
        st.Page(memory.render, title="Memory", icon="🧠", url_path="memory"),
        st.Page(
            connect.render, title="Connect AI tools", icon="🔌", url_path="connect"
        ),
    ]
    settings_page = None
    if not is_admin():
        pages.append(
            st.Page(my_files.render, title="My files", icon="📁", url_path="files")
        )
    if is_admin():
        settings_page = st.Page(
            settings.render, title="Settings", icon="⚙️", url_path="settings"
        )
        pages += [
            st.Page(sources.render, title="Data sources", icon="🗄️", url_path="sources"),
            st.Page(users.render, title="Users", icon="👥", url_path="users"),
            settings_page,
        ]
    navigation = st.navigation(pages)
    account_menu()
    if settings_page and st.session_state.pop("go_to_settings", False):
        st.switch_page(settings_page)
    navigation.run()
