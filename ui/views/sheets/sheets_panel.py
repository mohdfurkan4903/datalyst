import pandas as pd
import streamlit as st

from ui.design import ago, section, written
from ui.session import call, client, may_upload, needed
from ui.views.sheets.change_sheets import change_form
from ui.views.uploads_off import say_uploads_are_off

KIND = "google-sheets"


def panel(source: dict) -> None:
    about = needed(lambda: client().sheets.about(source["id"]))
    section("Google Sheets", "Fetched every 15 minutes. Each tab with data is a table.")
    _show_sheets(about["sheets"])
    if about["service_account"]:
        st.caption(f"Read as {written(about['service_account'])}")
    _fetch_button(source["id"])
    if may_upload():
        with st.expander("Change the sheets or the key", key=f"sheets-{source['id']}"):
            change_form(source["id"], about)
    else:
        say_uploads_are_off()


def _show_sheets(sheets: list[dict]) -> None:
    rows = [
        {
            "Sheet": sheet["title"],
            "Tables": ", ".join(sheet["tables"]),
            "Fetched": ago(sheet["fetched_at"]),
            "Link": sheet["link"],
        }
        for sheet in sheets
    ]
    st.dataframe(
        pd.DataFrame(rows),
        width="stretch",
        hide_index=True,
        column_config={"Link": st.column_config.LinkColumn(display_text="Open")},
    )


def _fetch_button(source_id: int) -> None:
    if not st.button("Fetch now", icon=":material/sync:", key=f"fetch-{source_id}"):
        return
    with st.spinner("Fetching…"):
        fetched = call(lambda: client().sheets.refresh(source_id), "Fetched")
    if fetched:
        st.rerun()
