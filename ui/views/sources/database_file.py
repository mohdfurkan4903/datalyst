import streamlit as st

from ui.design import ago, file_size, section
from ui.session import call, client, may_upload, upload_limit_mb
from ui.views.sources.file_types import DATABASE_TYPES
from ui.views.uploads_off import say_uploads_are_off


def show_database_file(source: dict) -> None:
    saved = call(lambda: client().files.database(source["id"]))
    section("Database file")
    if saved:
        size, age = file_size(saved["size_bytes"]), ago(saved["updated_at"])
        st.caption(f"{size}, uploaded {age}.")
    if may_upload():
        st.caption(
            "This is a copy: upload the file again to bring in newer data. Close the "
            "program that uses it first, or its latest changes may be missing."
        )
        _replace_form(source["id"])
    else:
        say_uploads_are_off()


def _replace_form(source_id: int) -> None:
    with st.form(f"replace-db-{source_id}", clear_on_submit=True, border=False):
        upload = st.file_uploader(
            "Replace with a newer copy",
            type=DATABASE_TYPES,
            max_upload_size=upload_limit_mb(),
        )
        # Only on the click: the file is still there when the page is drawn again.
        if not st.form_submit_button("Replace"):
            return
        if upload is None:
            st.error("Choose a file first.")
        elif call(
            lambda: client().files.replace_database(
                source_id, upload.name, upload.getvalue()
            ),
            "Database replaced",
        ):
            st.rerun()
