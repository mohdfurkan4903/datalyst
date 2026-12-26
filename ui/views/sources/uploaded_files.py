import pandas as pd
import streamlit as st

from ui.design import ago, file_size, plain, section
from ui.removing import choose_to_remove
from ui.session import (
    attempt,
    call,
    client,
    may_upload,
    needed,
    succeeded,
    upload_limit_mb,
)
from ui.views import pdf
from ui.views.sources.file_types import FILE_TYPES
from ui.views.sources.upload_notes import keep_upload_notes
from ui.views.uploads_off import say_uploads_are_off

PDF_FOR_THIS_SOURCE = "add"


def show_uploaded_files(source: dict) -> None:
    files = needed(lambda: client().files.all(source["id"]))
    section(
        "Files",
        "Each CSV or Parquet file, each sheet of an Excel workbook with several sheets, "
        "and each table of a PDF is a table.",
    )
    if files:
        _show_tables(files)
        _remove_table(source["id"], [file["table"] for file in files])
    if may_upload():
        pdf.review(PDF_FOR_THIS_SOURCE, _add_checked_tables)
        _add_file_form(source)
    else:
        say_uploads_are_off()


def _show_tables(files: list[dict]) -> None:
    tables = [
        {
            "Table": file["table"],
            "Size": file_size(file["size_bytes"]),
            "Updated": ago(file["updated_at"]),
        }
        for file in files
    ]
    st.dataframe(pd.DataFrame(tables), width="stretch", hide_index=True)


def _remove_table(source_id: int, tables: list[str]) -> None:
    table = choose_to_remove(
        "Remove a table",
        "Table",
        {name: name for name in tables},
        "This deletes its data from Datalyst. It can't be undone.",
        "Remove table",
        key=f"remove-file-{source_id}",
    )
    if table is not None and succeeded(
        lambda: client().files.delete(source_id, table), "Removed"
    ):
        st.rerun()


def _add_file_form(source: dict) -> None:
    with st.form(f"add-file-{source['id']}", clear_on_submit=True, border=False):
        upload = st.file_uploader(
            "Add a file. A newer version with the same name replaces its tables.",
            type=FILE_TYPES,
            max_upload_size=upload_limit_mb(),
        )
        # Only on the click: the file is still there when the page is drawn again.
        if not st.form_submit_button("Add file"):
            return
        if upload is None:
            st.error("Choose a file first.")
        elif pdf.is_pdf(upload.name):
            pdf.start(
                [(upload.name, upload.getvalue())],
                kind=PDF_FOR_THIS_SOURCE,
                source=source["id"],
                policy=source["llm_data_policy"],
            )
            st.rerun()
        else:
            _add_file(source["id"], upload.name, upload.getvalue())


def _add_file(source_id: int, name: str, content: bytes) -> None:
    tables = call(lambda: client().files.add(source_id, name, content))
    if tables:
        st.toast(_what_was_done(tables, "File added"))
        keep_upload_notes(_notes_about(tables))
        st.rerun()


def _add_checked_tables(files: list[tuple[str, bytes]], about: dict) -> str | None:
    """Add the tables approved from a PDF. Returns what went wrong, or None."""
    [(name, content)] = files
    tables, error = attempt(lambda: client().files.add(about["source"], name, content))
    if tables:
        keep_upload_notes(_notes_about(tables))
        st.toast(_what_was_done(tables, "Tables added"))
    return error


def _what_was_done(tables: list[dict], if_all_new: str) -> str:
    updated = [plain(table["table"]) for table in tables if table["replaced"]]
    return f"Updated {', '.join(updated)}" if updated else if_all_new


def _notes_about(tables: list[dict]) -> list[str]:
    return [note for table in tables for note in table["notes"]]
