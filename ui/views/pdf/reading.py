from concurrent.futures import wait

import streamlit as st

from ui.session import attempt, client, in_background
from ui.views.pdf.corrections import editable_table
from ui.views.pdf.review_state import redraw_window


def read_tables(file: dict, policy: str) -> None:
    """Have the server look for tables. Afterwards ``file`` has an ``error``, or what
    was ``found`` and the ``tables`` to correct."""
    api = client()
    job = in_background(
        lambda: api.pdfs.tables(
            file["name"], file["data"], file["password"], file["pages"], policy
        )
    )
    with st.spinner("Reading the tables… Scanned pages take longer."):
        wait([job])
    found, error = attempt(job.result)
    file["reads"] = file.get("reads", 0) + 1  # new tables need new widgets
    if error is not None:
        file["error"] = error
        return
    file["found"] = found
    file["pictures"] = {}
    file["turns"] = {
        int(page): degrees // 90 for page, degrees in found.get("turns", {}).items()
    }
    file.pop("shown", None)
    file["tables"] = [editable_table(table) for table in found["tables"]]


def read_again_form(file: dict, key: str, is_open: bool) -> None:
    with (
        st.expander("Password or pages", expanded=is_open),
        st.form(f"{key}-again"),
    ):
        password = st.text_input("Password", type="password", value=file["password"])
        pages = st.text_input(
            "Pages",
            value=file["pages"],
            placeholder="All",
            help="Such as 12 or 12-40.",
        )
        if st.form_submit_button("Read again"):
            file.update(password=password, pages=pages)
            file.pop("found", None)
            file.pop("error", None)
            redraw_window()
