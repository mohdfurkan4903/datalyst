import streamlit as st

from ui.session import (
    attempt,
    call,
    clear_form,
    client,
    form_key,
    is_admin,
    upload_limit_mb,
)
from ui.views import pdf
from ui.views.privacy import policy_choice
from ui.views.sources.added_source import show_as_added
from ui.views.sources.file_types import DATABASE_TYPES, FILE_TYPES
from ui.views.who_can_use import who_can_use

FORM = "upload-source"
PDF_FOR_NEW_SOURCE = "new"


def add_upload_form() -> None:
    pdf.review(PDF_FOR_NEW_SOURCE, _create_from_checked_tables)
    form = form_key(FORM)
    with st.form(form, border=False):
        st.caption(
            "Upload a CSV, Excel, Parquet, PDF or SQLite file to ask questions about it. "
            "You can add more files to the source afterwards, except to a SQLite "
            "database, which is a source of its own."
        )
        name = st.text_input("Name", placeholder="Sales 2024", key=f"{form}-name")
        upload = st.file_uploader(
            "CSV, Excel, Parquet, PDF or SQLite file",
            type=[*FILE_TYPES, *DATABASE_TYPES],
            max_upload_size=upload_limit_mb(),
        )
        policy = policy_choice(key=f"{form}-policy")
        open_to_all = is_admin() and who_can_use(f"{form}-who")
        if not st.form_submit_button("Upload and add", type="primary"):
            return
        name = name.strip()
        if not name or upload is None:
            st.error("Give the source a name and choose a file.")
        elif pdf.is_pdf(upload.name):
            files = [(upload.name, upload.getvalue())]
            pdf.start(
                files,
                kind=PDF_FOR_NEW_SOURCE,
                name=name,
                policy=policy,
                open_to_all=open_to_all,
            )
            st.rerun()
        else:
            _create(name, upload.name, upload.getvalue(), policy, open_to_all)


def _create(
    name: str, file_name: str, content: bytes, policy: str, open_to_all: bool
) -> None:
    source = call(
        lambda: client().files.upload_as_source(
            name, file_name, content, policy, open_to_all
        )
    )
    if source:
        show_as_added(source)
        clear_form(FORM)
        st.rerun()


def _create_from_checked_tables(
    files: list[tuple[str, bytes]], about: dict
) -> str | None:
    """A new source with the tables approved from a PDF. Returns what went wrong, or
    None."""
    [(file_name, content)] = files
    source, error = attempt(
        lambda: client().files.upload_as_source(
            about["name"], file_name, content, about["policy"], about["open_to_all"]
        )
    )
    if source:
        show_as_added(source)
        clear_form(FORM)
    return error
