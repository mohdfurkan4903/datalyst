import streamlit as st

from ui.session import is_admin
from ui.views import s3, sheets
from ui.views.sources.add_database import add_database_form
from ui.views.sources.add_upload import add_upload_form
from ui.views.sources.added_source import show_as_added


def show_add_data() -> None:
    if is_admin():
        database_tab, upload_tab, sheets_tab, bucket_tab = st.tabs(
            ["Database", "Upload a file", "Google Sheets", "S3 bucket"]
        )
        with database_tab:
            add_database_form()
        with bucket_tab:
            s3.add_form(show_as_added)
    else:
        upload_tab, sheets_tab = st.tabs(["Upload a file", "Google Sheets"])
    with upload_tab:
        add_upload_form()
    with sheets_tab:
        sheets.add_form(show_as_added)
