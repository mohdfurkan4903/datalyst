"""The tables of a PDF are only added once a person has checked them."""

import streamlit as st

from ui.design import count
from ui.session import attempt, call, client
from ui.views import pdf

PDF_IN_BUCKET = "s3"


def show_pdfs(source: dict, pdfs: list[dict]) -> None:
    pdf.review(PDF_IN_BUCKET, _add_checked_tables)
    if not pdfs:
        return
    unchecked = [file["key"] for file in pdfs if not file["checked"]]
    if unchecked:
        st.info(
            f"{count(len(unchecked), 'PDF')} to check before the tables can be used."
        )
    chosen = _choose_pdf(source["id"], pdfs, unchecked)
    if chosen is None:
        return
    content = call(lambda: client().s3.pdf(source["id"], chosen["key"]))
    if content:
        file_name = chosen["key"].rsplit("/", 1)[-1]
        pdf.start(
            [(file_name, content)],
            kind=PDF_IN_BUCKET,
            source=source["id"],
            key=chosen["key"],
            version=chosen["version"],
            policy=source["llm_data_policy"],
        )
        st.rerun()


def _choose_pdf(source_id: int, pdfs: list[dict], unchecked: list[str]) -> dict | None:
    """The PDF to check now, once the button is clicked."""
    # Those already checked too: maybe a table was left out.
    checked = [file["key"] for file in pdfs if file["checked"]]
    with st.container(horizontal=True, vertical_alignment="bottom"):
        chosen_key = st.selectbox(
            "PDF",
            unchecked + checked,
            format_func=lambda key: key if key in unchecked else f"{key} (checked)",
            key=f"s3-pdf-{source_id}",
        )
        if not st.button("Check tables", key=f"s3-check-{source_id}"):
            return None
    return next(file for file in pdfs if file["key"] == chosen_key)


def _add_checked_tables(files: list[tuple[str, bytes]], about: dict) -> str | None:
    """Add the tables approved from a PDF. Returns what went wrong, or None."""
    [(name, content)] = files
    _, error = attempt(
        lambda: client().s3.add_pdf(
            about["source"], about["key"], about["version"], name, content
        )
    )
    return error
