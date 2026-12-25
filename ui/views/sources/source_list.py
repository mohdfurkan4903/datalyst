import streamlit as st

from ui.design import nothing_yet, page_title, row, rows
from ui.session import is_admin, may_upload, source_label, user_names
from ui.views.sources.about_source import about_source, can_manage
from ui.views.sources.navigation import open_add_data, open_source


def show_list(sources: list[dict]) -> None:
    page_title(
        "Data",
        "The databases and files you can ask about.",
        action="Add data" if may_upload() else None,
        on_action=open_add_data,
    )
    if not sources:
        _show_how_to_start()
        return
    names_by_user_id = user_names() if is_admin() else {}
    with rows("sources"):
        for source in sources:
            _show_row(source, added_by=names_by_user_id.get(source.get("owner_id")))


def _show_how_to_start() -> None:
    if is_admin():
        nothing_yet(
            "Add your first database, upload a file, or connect a Google Sheet or an S3 "
            "bucket."
        )
    elif may_upload():
        nothing_yet(
            "Upload a CSV, Excel, Parquet, PDF or SQLite file, or connect a "
            "Google Sheet, to ask about it."
        )
    else:
        nothing_yet("No data yet. Ask an admin for access to a data source.")


def _show_row(source: dict, added_by: str | None) -> None:
    with row(
        f"source-{source['id']}",
        source_label(source),
        about_source(source, added_by),
        source["status"],
    ):
        if can_manage(source):
            st.button(
                "Manage",
                key=f"manage-{source['id']}",
                on_click=open_source,
                args=(source["id"],),
            )
