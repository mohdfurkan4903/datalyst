"""The window that shows the tables found in a PDF next to its pages. Only what is
approved here is added: a misread number would give a wrong answer later."""

import json
from collections.abc import Callable
from concurrent.futures import wait
from io import BytesIO

import pandas as pd
import streamlit as st
from PIL import Image
from streamlit.errors import StreamlitAPIException

from ui.design import count, plain, written
from ui.session import attempt, client, in_background

PDF_TYPES = ["pdf"]
CHECKED = ".pdf.json"
_REVIEW = "pdf_review"
NAMES_PER_ROW = 3


def is_pdf(name: str) -> bool:
    return name.lower().endswith(".pdf")


def shown_name(name: str) -> str:
    """The file's own name, also once its tables were approved."""
    return name.removesuffix(".json") if name.lower().endswith(CHECKED) else name


def start(files: list[tuple[str, bytes]], **about) -> None:
    """Have these PDFs checked. ``about`` comes back with the approved
    tables; its ``policy`` is what the AI model may see of them."""
    number = st.session_state.get("pdf_reviews", 0) + 1
    st.session_state.pdf_reviews = number
    st.session_state[_REVIEW] = {
        "number": number,
        "files": [
            {"name": name, "data": data, "password": "", "pages": ""}
            for name, data in files
        ],
        "approved": [],
        "about": about,
    }


def waiting(kind: str) -> bool:
    review = st.session_state.get(_REVIEW)
    return bool(review) and review["about"].get("kind") == kind


def review(
    kind: str,
    approved: Callable[[list[tuple[str, bytes]], dict], str | None],
    cancelled: Callable[[dict], None] = lambda about: None,
) -> None:
    """Show the window if PDFs of this ``kind`` wait to be checked. ``approved``
    adds the tables, and returns what went wrong or None."""
    if not waiting(kind):
        return

    def cancel() -> None:
        about = st.session_state.pop(_REVIEW, {}).get("about")
        if about is not None:
            cancelled(about)

    # Closed by its buttons only: a stray key or click would lose the corrections.
    @st.dialog("Check the tables", width="large", dismissible=False)
    def window() -> None:
        state = st.session_state.get(_REVIEW)
        if state is None:
            return
        file = state["files"][len(state["approved"])]
        tables = _file(state, file)
        with st.container(horizontal=True):
            if tables is not None and st.button(
                f"Add {count(len(tables), 'table')}" if tables else "Add tables",
                type="primary",
                disabled=not tables,
            ):
                _approve(state, file, tables, approved)
            if st.button("Cancel"):
                cancel()
                st.rerun()

    window()


def _redraw() -> None:
    """Only the window when it can be, or the whole page, which opens it again."""
    try:
        st.rerun(scope="fragment")
    except StreamlitAPIException:
        st.rerun()


def _approve(state: dict, file: dict, tables: list[dict], approved: Callable) -> None:
    names = [t["name"] for t in tables]
    if not all(names) or len(set(names)) < len(names):
        st.error("Give every table a name of its own.")
        return
    content = json.dumps({"tables": tables}).encode()
    done = [*state["approved"], (f"{file['name']}.json", content)]
    if len(done) < len(state["files"]):
        state["approved"] = done
        _redraw()
    with st.spinner("Adding…"):
        error = approved(done, state["about"])
    if error is not None:
        st.error(written(error))
        return
    st.session_state.pop(_REVIEW, None)
    st.rerun()


def _file(state: dict, file: dict) -> list[dict] | None:
    """One PDF. Returns the tables to add, or None while there is nothing to add."""
    key = f"pdf-{state['number']}-{len(state['approved'])}"
    if len(state["files"]) > 1:
        st.caption(f"File {len(state['approved']) + 1} of {len(state['files'])}")
    st.markdown(f"**{plain(file['name'])}**")
    if "found" not in file and "error" not in file:
        _read(file, state["about"].get("policy", "rows"))
    if "error" in file:
        st.error(written(file["error"]))
        _read_again(file, key, open_=True)
        return None
    found = file["found"]
    for note in found["notes"]:
        st.warning(written(note))
    if not found["tables"]:
        st.info("No tables were found in this PDF.")
        _read_again(file, key, open_=False)
        return None
    tables = file["tables"]
    at = 0
    if len(tables) > 1:
        at = st.selectbox(
            f"{len(tables)} tables were found",
            range(len(tables)),
            format_func=lambda i: _label(i, tables[i]),
            key=f"{key}-table",
        )
    if file.get("shown") not in (None, at):
        _settle(tables[file["shown"]])  # Streamlit forgets what is not on screen
    file["shown"] = at
    _table(file, tables[at], f"{key}-{file['reads']}-{at}")
    _read_again(file, key, open_=False)
    return [_checked(t) for t in tables if t["wanted"]]


def _read(file: dict, policy: str) -> None:
    api = client()
    job = in_background(
        lambda: api.pdfs.tables(
            file["name"], file["data"], file["password"], file["pages"], policy
        )
    )
    with st.spinner("Reading the tables… Scanned pages take longer."):
        wait([job])
    file["found"], error = attempt(job.result)
    file["reads"] = file.get("reads", 0) + 1
    if error is not None:
        del file["found"]
        file["error"] = error
        return
    turns = file["found"].get("turns", {})
    file["pictures"] = {}
    file["turns"] = {int(page): turn // 90 for page, turn in turns.items()}
    file.pop("shown", None)
    file["tables"] = [
        {
            **table,
            "found_as": table["name"],
            "wanted": True,
            "version": 0,
            "base": _frame(table["rows"], len(table["columns"])),
        }
        for table in file["found"]["tables"]
    ]


def _read_again(file: dict, key: str, open_: bool) -> None:
    with st.expander("Password or pages", expanded=open_), st.form(f"{key}-again"):
        password = st.text_input("Password", type="password", value=file["password"])
        pages = st.text_input(
            "Pages",
            value=file["pages"],
            placeholder="All",
            help="Such as 12 or 12-40.",
        )
        if st.form_submit_button("Read again"):
            file.update(password=password, pages=pages)
            for old in ("found", "error"):
                file.pop(old, None)
            _redraw()


def _table(file: dict, table: dict, key: str) -> None:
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
    page, values = st.columns(2)
    with page:
        _picture(file, table["pages"], key)
    with values:
        st.caption("Correct what differs from the page. The column names:")
        titles = _titles(table["columns"], key)
        if titles != table.get("titles", titles):
            _keep_values(table)  # a grid with other headers starts afresh
        table["titles"] = titles
        st.caption("The values. The empty row at the end adds one:")
        table["edited"] = st.data_editor(
            table["base"],
            column_config={
                i: st.column_config.TextColumn(title or "(no name)")
                for i, title in zip(_ids(table), table["titles"], strict=True)
            },
            key=f"{key}-rows-{table['version']}",
            num_rows="dynamic",
            width="stretch",
            hide_index=True,
        )


def _titles(columns: list[str], key: str) -> list[str]:
    """The column names, as corrected."""
    titles = []
    for first in range(0, len(columns), NAMES_PER_ROW):
        some = columns[first : first + NAMES_PER_ROW]
        for i, box in enumerate(st.columns(NAMES_PER_ROW)[: len(some)], first):
            titles.append(
                box.text_input(
                    f"Name of column {i + 1}",
                    value=columns[i],
                    key=f"{key}-title-{i}",
                    label_visibility="collapsed",
                ).strip()
            )
    return titles


def _picture(file: dict, pages: list[int], key: str) -> None:
    page = pages[0]
    if len(pages) > 1:
        page = st.selectbox(
            "Page", pages, format_func=lambda p: f"Page {p}", key=f"{key}-page"
        )
    else:
        st.caption(f"Page {page}")
    if page not in file["pictures"]:
        picture, error = attempt(
            lambda: client().pdfs.page(
                file["name"], file["data"], file["password"], page
            )
        )
        if error is not None:
            st.caption(written(error))
            return
        file["pictures"][page] = picture
    turns = file["turns"]
    # For a page whose right way up was not found.
    if st.button("Turn the page", icon=":material/rotate_right:", key=f"{key}-turn"):
        turns[page] = (turns.get(page, 0) + 1) % 4
    picture = Image.open(BytesIO(file["pictures"][page]))
    st.image(picture.rotate(-90 * turns.get(page, 0), expand=True), width="stretch")


def _settle(table: dict) -> None:
    """Keep the corrections made to a table that is no longer on screen."""
    if "edited" in table:
        _keep_values(table)
        table["columns"] = table.pop("titles")


def _keep_values(table: dict) -> None:
    table["base"] = table.pop("edited").reset_index(drop=True)
    table["version"] += 1


def _checked(table: dict) -> dict:
    frame = table.get("edited", table["base"])
    rows = [
        ["" if pd.isna(v) else str(v) for v in row]
        for row in frame.itertuples(index=False, name=None)
    ]
    return {
        "name": table["name"],
        "columns": table.get("titles", table["columns"]),
        "rows": rows,
        "about": table["about"],
    }


def _label(index: int, table: dict) -> str:
    pages = table["pages"]
    where = f"page {pages[0]}" if len(pages) == 1 else f"pages {pages[0]}-{pages[-1]}"
    # The name as found: a label that changes would move the choice back to the first.
    return f"{index + 1}. {table['found_as']} ({where})"


def _ids(table: dict) -> list[str]:
    return [str(i) for i in range(len(table["columns"]))]


def _frame(rows: list[list[str]], width: int) -> pd.DataFrame:
    return pd.DataFrame(rows, columns=[str(i) for i in range(width)], dtype=str)
