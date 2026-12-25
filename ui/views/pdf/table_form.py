import streamlit as st

from ui.design import written
from ui.views.pdf.corrections import column_ids, restart_grid
from ui.views.pdf.page_picture import show_page

NAMES_PER_ROW = 3


def edit_table(file: dict, table: dict, key: str) -> None:
    """A table next to its page. Every correction goes into ``table``."""
    for doubt in table["doubts"]:
        st.warning(written(doubt))
    with st.container(horizontal=True, vertical_alignment="bottom"):
        table["name"] = st.text_input(
            "Table name", value=table["name"], key=f"{key}-name"
        ).strip()
        table["wanted"] = st.checkbox(
            "Add this table", value=table["wanted"], key=f"{key}-wanted"
        )
    table["about"] = st.text_input(
        "Note for the AI model",
        value=table["about"],
        max_chars=300,
        key=f"{key}-about",
        help="Say what the amounts are counted in, such as: Amounts in ₹ lakhs.",
    ).strip()
    page_side, values_side = st.columns(2)
    with page_side:
        show_page(file, table["pages"], key)
    with values_side:
        _edit_column_names(table, key)
        _edit_values(table, key)


def _edit_column_names(table: dict, key: str) -> None:
    st.caption("Correct what differs from the page. The column names:")
    names = table["columns"]
    titles = []
    for first in range(0, len(names), NAMES_PER_ROW):
        names_in_row = names[first : first + NAMES_PER_ROW]
        boxes = st.columns(NAMES_PER_ROW)
        for index, name in enumerate(names_in_row, first):
            title = boxes[index - first].text_input(
                f"Name of column {index + 1}",
                value=name,
                key=f"{key}-title-{index}",
                label_visibility="collapsed",
            )
            titles.append(title.strip())
    if titles != table.get("titles", titles):
        restart_grid(table)  # one with other headers would lose its corrections
    table["titles"] = titles


def _edit_values(table: dict, key: str) -> None:
    st.caption("The values. The empty row at the end adds one:")
    headers = {
        column_id: st.column_config.TextColumn(title or "(no name)")
        for column_id, title in zip(column_ids(table), table["titles"], strict=True)
    }
    table["edited"] = st.data_editor(
        table["base"],
        column_config=headers,
        key=f"{key}-rows-{table['version']}",
        num_rows="dynamic",
        width="stretch",
        hide_index=True,
    )
