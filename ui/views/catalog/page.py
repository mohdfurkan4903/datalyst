import streamlit as st

from ui.design import back, nothing_yet, page_title
from ui.session import client, is_admin, needed
from ui.views.catalog.describing import described_source, show_describing
from ui.views.catalog.examples import show_examples
from ui.views.catalog.links import show_links
from ui.views.catalog.navigation import open_table_list, opened_table
from ui.views.catalog.source_picker import pick_source
from ui.views.catalog.source_text import show_source_text
from ui.views.catalog.table_list import show_table_list
from ui.views.catalog.table_page import show_table
from ui.views.catalog.terms import show_terms


def render() -> None:
    sources = needed(client().sources.all)
    source_id, table_name = opened_table()
    for source in sources:
        if source["id"] == described_source() and is_admin():
            show_describing(source)
            return
        if source["id"] == source_id:
            back("All tables", open_table_list)
            show_table(source, table_name)
            return
    _show_overview(sources)


def _show_overview(sources: list[dict]) -> None:
    about = "What Datalyst knows about your data. It uses this to answer questions."
    if is_admin():
        about += " Correct anything that is wrong."
    page_title("Tables", about)
    if not sources:
        nothing_yet("No data yet. Add some under Data.")
        return
    source = pick_source(sources)
    show_source_text(source)
    tables_tab, links_tab, terms_tab, examples_tab = st.tabs(
        ["Tables", "Links", "Business terms", "Examples"]
    )
    with tables_tab:
        show_table_list(source)
    with links_tab:
        show_links(source)
    with terms_tab:
        show_terms(source)
    with examples_tab:
        show_examples(source)
