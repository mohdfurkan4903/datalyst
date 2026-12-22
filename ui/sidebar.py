"""The left side of the app: your chats, or the settings pages, and your account."""

import uuid

import streamlit as st

from ui.client import ApiError
from ui.session import client, current_user, page_link, sign_out

CHATS_SHOWN = 30
CHATS_MOST = 200  # as many as the API gives

# Streamlit centers button labels and has no list of links with a menu at the
# bottom, so these few rules are ours. Colors come from the theme. The names of
# buttons in "icons-" rows are only hidden from view: screen readers need them.
_STYLE = """<style>
.st-key-chats button, .st-key-new-chat button, .st-key-account button {
  justify-content: flex-start; padding-left: .5rem; padding-right: .5rem;
}
.st-key-chats button > div, .st-key-new-chat button > div,
.st-key-account button > div, .st-key-account button > div > div:first-child {
  justify-content: flex-start; min-width: 0; width: 100%;
}
.st-key-chats { gap: 0; }
.st-key-chats button p {
  overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
}
.st-key-chats button:hover, .st-key-open-chat button {
  background: rgba(128, 128, 128, .16);
}
[data-testid="stSidebarUserContent"] { padding-bottom: 0; }
[data-testid="stSidebarUserContent"] > div > [data-testid="stVerticalBlock"] {
  min-height: calc(100dvh - 5rem);
}
[data-testid="stLayoutWrapper"]:has(> .st-key-account) {
  position: sticky; bottom: 0; margin-top: auto; z-index: 1;
  background: var(--st-secondary-background-color);
}
.st-key-account { padding: .5rem 0 1rem; }
[class*="st-key-icons-"] button [data-testid="stMarkdownContainer"] {
  position: absolute; width: 1px; height: 1px; overflow: hidden;
  clip-path: inset(50%);
}
[class*="st-key-icons-"] button > div > div[aria-hidden="true"] { display: none; }
</style>"""


def style() -> None:
    st.html(_STYLE)


def chat_list(place, chats: list[dict], open_id: int | None) -> None:
    """New chat, then earlier chats. A click is kept in ``open_chat`` for the page."""
    with place:
        with st.container(key="new-chat"):
            st.button(
                "New chat",
                icon=":material/edit_square:",
                type="tertiary",
                width="stretch",
                on_click=_request,
                args=(None,),
            )
        if not chats:
            return
        st.caption("Recent")
        shown = st.session_state.get("chats_shown", CHATS_SHOWN)
        with st.container(key="chats"):
            for chat in chats[:shown]:
                key = "open-chat" if chat["id"] == open_id else f"chat-{chat['id']}"
                with st.container(key=key):
                    st.button(
                        plain(chat["title"]),
                        key=f"open-{chat['id']}",
                        type="tertiary",
                        width="stretch",
                        on_click=_request,
                        args=(chat["id"],),
                    )
            if len(chats) > shown:
                st.button(
                    "Show more",
                    type="tertiary",
                    width="stretch",
                    on_click=_show_more,
                )


_CLOSE = """<script>
if (window.innerWidth < 768)
  document.querySelector('[data-testid="stSidebarCollapseButton"] button')?.click();
</script>"""


def close_on_phone() -> None:
    """On a phone the list covers the page: out of the way once a chat is picked."""
    with st.container(key=f"close-{uuid.uuid4().hex}"):
        st.html(_CLOSE, unsafe_allow_javascript=True)


def _request(conversation_id: int | None) -> None:
    st.session_state.open_chat = conversation_id


def _show_more() -> None:
    st.session_state.chats_shown = CHATS_MOST


def plain(text: str) -> str:
    """Text for a label, where Markdown would be drawn: shown as it was typed."""
    return "".join(f"\\{c}" if c in "\\`*_{}[]()#+-.!|~<>$:" else c for c in text)


def settings_menu(place, everyone: list, admins: list) -> None:
    with place:
        page_link("chat", "Back to chats", icon=":material/arrow_back:")
        for page in everyone:
            st.page_link(page)
        if admins:
            st.caption("Admins only")
            for page in admins:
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
            _change_password()
        if st.button("Sign out", icon=":material/logout:", width="stretch"):
            sign_out()
            st.rerun()


def _change_password() -> None:
    with st.form("password", clear_on_submit=True, border=False):
        current = st.text_input("Current password", type="password")
        new = st.text_input("New password (10+ characters)", type="password")
        again = st.text_input("New password again", type="password")
        if not st.form_submit_button("Change password"):
            return
        if new != again:
            st.error("The new passwords do not match.")
            return
        try:
            client().change_password(current, new)
        except ApiError as e:
            st.error(e.message)
        else:
            sign_out("Password changed. Sign in with the new password.")
            st.rerun()
