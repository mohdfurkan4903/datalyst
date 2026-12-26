import streamlit as st
from streamlit.delta_generator import DeltaGenerator
from streamlit.navigation.page import StreamlitPage

from ui.design import plain
from ui.session import current_user, end_session, page_link
from ui.sidebar.change_password import change_password_form


def settings_menu(
    place: DeltaGenerator,
    pages: list[StreamlitPage],
    admin_pages: list[StreamlitPage],
) -> None:
    with place:
        page_link("chat", "Back to chats", icon=":material/arrow_back:")
        for page in pages:
            st.page_link(page)
        if admin_pages:
            st.caption("Admin")
            for page in admin_pages:
                st.page_link(page)


def account_menu(page: str) -> None:
    """``page`` keeps the menu from staying open after a link in it was clicked."""
    user = current_user()
    with (
        st.sidebar,
        st.container(key="account"),
        st.popover(
            plain(user.get("name") or user.get("email") or "Account"),
            icon=":material/account_circle:",
            type="tertiary",
            width="stretch",
            key=f"account-menu-{page}",
        ),
    ):
        st.text(user.get("email") or "")
        page_link("data", "Settings", icon=":material/settings:")
        with st.expander("Change password"):
            change_password_form()
        if st.button("Sign out", icon=":material/logout:", width="stretch"):
            end_session()
            st.rerun()
