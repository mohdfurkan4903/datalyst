import pandas as pd
import streamlit as st

from ui.design import ago, page_title, plain, section
from ui.session import client, is_admin, needed
from ui.views.catalog.edit_description import edit_description
from ui.views.catalog.link_rules import is_used, link_title
from ui.views.catalog.table_texts import about_table, description_in_use


def show_table(source: dict, name: str) -> None:
    table = needed(lambda: client().catalog.table(source["id"], name))
    page_title(plain(name), about_table(table))
    st.text(description_in_use(table) or "No description yet.")
    if table.get("synced_at"):
        st.caption(f"Structure read {ago(table['synced_at'])}")
    _show_columns(table["columns"])
    _show_used_links(source["id"], name)
    if is_admin():
        edit_description(source["id"], name, table)


def _show_columns(columns: list[dict]) -> None:
    section("Columns")
    shown = [
        {
            "Column": column["name"],
            "Type": column["data_type"],
            "Key": "Primary key" if column["is_primary_key"] else "",
            "Description": description_in_use(column) or "",
            "Examples": ", ".join(map(str, column.get("sample_values") or [])),
        }
        for column in columns
    ]
    st.dataframe(pd.DataFrame(shown), width="stretch", hide_index=True)


def _show_used_links(source_id: int, table_name: str) -> None:
    links = needed(lambda: client().catalog.relationships(source_id))
    used = [link for link in links if is_used(link) and _touches(link, table_name)]
    if not used:
        return
    section("Linked to")
    for link in used:
        st.text(link_title(link))


def _touches(link: dict, table_name: str) -> bool:
    """Both ends of a link are columns, such as public.orders.id."""
    columns_of_table = f"{table_name}."
    return link["child"].startswith(columns_of_table) or link["parent"].startswith(
        columns_of_table
    )
