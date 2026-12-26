from collections.abc import Callable
from typing import NamedTuple

import streamlit as st
from streamlit.delta_generator import DeltaGenerator
from streamlit.navigation.page import StreamlitPage

from ui.design import LOGO, page_title
from ui.session import is_admin
from ui.sidebar import account_menu, settings_menu, style
from ui.views import activity, ask, catalog, connect, memory, settings, sources, users

# Every page but the chat, for those who open one before they sign in.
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
# The parts of the session that say what is open on a page, and that page's path.
OPENED_ON_PAGE = {
    "data_view": "data",
    "table_view": "tables",
    "describing": "tables",
    "describe_offer": "data",
    "person_view": "people",
    "group_view": "people",
    "people_tab": "people",
}


class Pages(NamedTuple):
    chat: StreamlitPage
    data: StreamlitPage
    tables: StreamlitPage
    activity: StreamlitPage
    model: StreamlitPage
    for_everyone: list[StreamlitPage]
    for_admins: list[StreamlitPage]


def show_signed_out(entry_page: Callable[[], None]) -> None:
    _configure("wide")
    # Streamlit keeps the side of the page that was there before signing out.
    st.html(
        '<style>[data-testid="stSidebar"], [data-testid="stElementToolbar"] '
        "{ display: none; }</style>"
    )
    # A link to a page (or a reload after the session expired) lands on the
    # sign-in form instead of "Page not found", and stays on that page after.
    st.navigation(
        [
            st.Page(entry_page, title="Sign in", default=True),
            *(
                st.Page(entry_page, title="Sign in", url_path=path)
                for path in PAGE_PATHS
            ),
        ],
        position="hidden",
    ).run()


def show_signed_in() -> None:
    # Made first, so the account stays below it and is there while a page works.
    sidebar_top = st.sidebar.container()
    pages = _make_pages(sidebar_top)
    st.session_state.pages = _linked_pages(pages)
    page = st.navigation(_allowed_pages(pages), position="hidden")
    if is_admin() and st.session_state.pop("go_to_settings", False):
        st.switch_page(pages.model)

    is_chat = page is pages.chat
    account_menu("chat" if is_chat else "settings")
    _configure("wide" if page is pages.activity else "centered", page.title)
    style()
    if not is_chat:
        admin_pages = pages.for_admins if is_admin() else []
        settings_menu(sidebar_top, pages.for_everyone, admin_pages)
    _close_what_other_pages_opened(page.url_path)
    page.run()


def _make_pages(sidebar_top: DeltaGenerator) -> Pages:
    data = _page(sources.render, "Data", "database", "data")
    tables = _page(catalog.render, "Tables", "table", "tables")
    model = _page(settings.render, "AI model", "smart_toy", "model")
    what_happened = _page(activity.render, "Activity", "history", "activity")
    return Pages(
        chat=st.Page(lambda: ask.render(sidebar_top), title="Datalyst", default=True),
        data=data,
        tables=tables,
        activity=what_happened,
        model=model,
        for_everyone=[
            data,
            tables,
            _page(memory.render, "Memory", "psychology", "memory"),
            _page(connect.render, "Connect AI tools", "power", "connect"),
        ],
        for_admins=[
            _page(users.render, "People", "group", "people"),
            model,
            what_happened,
            _page(settings.render_advanced, "Advanced", "tune", "advanced"),
        ],
    )


def _page(
    render: Callable[[], None], title: str, icon: str, path: str
) -> StreamlitPage:
    return st.Page(render, title=title, icon=f":material/{icon}:", url_path=path)


def _allowed_pages(pages: Pages) -> list[StreamlitPage]:
    if is_admin():
        return [pages.chat, *pages.for_everyone, *pages.for_admins]
    # Users reach their own activity from Connect AI tools: what they ask here
    # is in their chats.
    not_theirs = [
        st.Page(_only_for_admins, title=page.title, url_path=page.url_path)
        for page in pages.for_admins
        if page is not pages.activity
    ]
    return [pages.chat, *pages.for_everyone, pages.activity, *not_theirs]


def _only_for_admins() -> None:
    page_title("Only for admins", "Ask an admin of Datalyst if you need this page.")


def _linked_pages(pages: Pages) -> dict[str, StreamlitPage]:
    """The pages that others link to, by the name ``page_link`` knows."""
    linked = {
        "chat": pages.chat,
        "data": pages.data,
        "tables": pages.tables,
        "activity": pages.activity,
    }
    if is_admin():
        linked["model"] = pages.model
    return linked


def _close_what_other_pages_opened(path: str) -> None:
    """Whoever comes back to a page sees the whole list again."""
    for opened, page_path in OPENED_ON_PAGE.items():
        if page_path != path:
            st.session_state.pop(opened, None)


def _configure(layout: str, title: str = "Datalyst") -> None:
    # Once in each run: a second layout would make the page jump on every click.
    name = title if title == "Datalyst" else f"{title} · Datalyst"
    st.set_page_config(page_title=name, page_icon=LOGO, layout=layout)
