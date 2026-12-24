import streamlit as st

from ui.design import count, nothing_yet, row, rows
from ui.session import client, needed
from ui.views.catalog.navigation import open_table
from ui.views.catalog.table_texts import about_table, full_name

MOST_SHOWN = 50


def show_table_list(source: dict) -> None:
    tables = needed(lambda: client().catalog.tables(source["id"]))
    if not tables:
        nothing_yet("No tables yet. Datalyst may still be reading this source.")
        return
    typed = st.text_input(
        "Search",
        placeholder="Search tables and columns",
        label_visibility="collapsed",
        key=f"tables-search-{source['id']}",
    )
    text = typed.strip().lower()
    found = [table for table in tables if _mentions(table, text)]
    st.caption(_how_many(found))
    with rows("tables"):
        for table in found[:MOST_SHOWN]:
            _show_row(source["id"], table)


def _mentions(table: dict, text: str) -> bool:
    searched = [full_name(table), table.get("description") or ""]
    for column in table["columns"]:
        searched += [column["name"], column.get("description") or ""]
    return any(text in name_or_text.lower() for name_or_text in searched)


def _how_many(found: list[dict]) -> str:
    number = count(len(found), "table")
    if len(found) <= MOST_SHOWN:
        return number
    return f"{number}. The first {MOST_SHOWN} are shown: search to find others."


def _show_row(source_id: int, table: dict) -> None:
    name = full_name(table)
    about = about_table(table)
    if table.get("description"):
        about += f" · {table['description']}"
    with row(f"table-{name}", name, about):
        st.button(
            "Open",
            key=f"open-table-{name}",
            on_click=open_table,
            args=(source_id, name),
        )
