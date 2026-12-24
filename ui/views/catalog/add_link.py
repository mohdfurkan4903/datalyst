import streamlit as st

from ui.session import call, client, needed
from ui.views.catalog.table_texts import full_name


@st.dialog("Add link")
def add_link(source_id: int) -> None:
    st.caption(
        "For example, orders.customer_id belongs to customers.id. Datalyst then "
        "knows how to combine the two tables."
    )
    tables = needed(lambda: client().catalog.tables(source_id))
    column_names = {
        full_name(table): [column["name"] for column in table["columns"]]
        for table in tables
    }
    child = _pick_column("Table", "Column", column_names, "child")
    parent = _pick_column("Belongs to table", "Column there", column_names, "parent")
    if not st.button("Add", type="primary", key="add-link"):
        return
    if not child or not parent:
        st.error("Choose both columns.")
    elif call(
        lambda: client().catalog.add_relationship(source_id, child, parent),
        "Link added",
    ):
        st.rerun()


def _pick_column(
    table_label: str, column_label: str, column_names: dict[str, list[str]], end: str
) -> str | None:
    """One ``end`` of the link, such as public.orders.id; None until it is chosen."""
    left, right = st.columns(2)
    table = left.selectbox(
        table_label, list(column_names), index=None, key=f"link-{end}-table"
    )
    column = right.selectbox(
        column_label,
        column_names.get(table, []),
        index=None,
        key=f"link-{end}-column-{table}",
    )
    return f"{table}.{column}" if table and column else None
