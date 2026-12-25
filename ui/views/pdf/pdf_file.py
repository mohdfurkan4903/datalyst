import streamlit as st

from ui.design import plain, written
from ui.views.pdf.corrections import approved_table, settle
from ui.views.pdf.reading import read_again_form, read_tables
from ui.views.pdf.table_form import edit_table


def show_file(review: dict, file: dict) -> list[dict] | None:
    """One PDF. Returns the tables to add, or None while there is nothing to add."""
    number, file_count = len(review["approved"]) + 1, len(review["files"])
    key = f"pdf-{review['number']}-{number - 1}"
    if file_count > 1:
        st.caption(f"File {number} of {file_count}")
    st.markdown(f"**{plain(file['name'])}**")
    if "found" not in file and "error" not in file:
        read_tables(file, review["about"].get("policy", "rows"))
    if "error" in file:
        st.error(written(file["error"]))
        read_again_form(file, key, is_open=True)
        return None
    for note in file["found"]["notes"]:
        st.warning(written(note))
    if not file["tables"]:
        st.info("No tables were found in this PDF.")
        read_again_form(file, key, is_open=False)
        return None
    _show_tables(file, key)
    read_again_form(file, key, is_open=False)
    return [approved_table(table) for table in file["tables"] if table["wanted"]]


def _show_tables(file: dict, key: str) -> None:
    """One table at a time, picked from a list when there are several."""
    tables = file["tables"]
    chosen = 0
    if len(tables) > 1:
        chosen = st.selectbox(
            f"{len(tables)} tables were found",
            range(len(tables)),
            format_func=lambda index: _label(index, tables[index]),
            key=f"{key}-table",
        )
    shown_before = file.get("shown")
    if shown_before not in (None, chosen):
        settle(tables[shown_before])  # Streamlit forgets what is not on screen
    file["shown"] = chosen
    edit_table(file, tables[chosen], f"{key}-{file['reads']}-{chosen}")


def _label(index: int, table: dict) -> str:
    first, last = table["pages"][0], table["pages"][-1]
    where = f"page {first}" if len(table["pages"]) == 1 else f"pages {first}-{last}"
    # The name as found: a label that changes would move the choice back to the first.
    return f"{index + 1}. {table['found_as']} ({where})"
