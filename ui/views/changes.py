"""Who signed in, and who changed people, access, sources and settings. For admins."""

import pandas as pd
import streamlit as st

from ui.design import local_time, nothing_yet
from ui.session import client, needed

PAGE = 100


def render() -> None:
    st.caption(
        "Who signed in, and who changed people, groups, access, sources, settings "
        "and access tokens."
    )
    search = st.text_input("Search", key="changes-search").strip()
    # The last entry of each page before this one. Another search starts again.
    seen = st.session_state.setdefault("changes-pages", {}).setdefault(search, [])
    entries = needed(
        lambda: client().activity.changes(
            search=search, before=seen[-1] if seen else None, limit=PAGE
        )
    )
    if entries:
        _show(entries)
    else:
        nothing_yet("Nothing else." if seen else "No changes match.")
    with st.container(horizontal=True):
        if seen and st.button("Newer"):
            seen.pop()
            st.rerun()
        if len(entries) == PAGE and st.button("Older"):
            seen.append(entries[-1]["id"])
            st.rerun()


def _show(entries: list[dict]) -> None:
    table = pd.DataFrame(
        {
            "When": local_time(entry["at"]),
            "Person": entry["person"],
            "What": entry["action"],
            "Name": entry["target"],
            "Details": entry["details"],
            "Reference": entry["reference"] or "",
        }
        for entry in entries
    )
    st.dataframe(
        table,
        width="stretch",
        hide_index=True,
        column_config={
            "When": st.column_config.DatetimeColumn(format="YYYY-MM-DD HH:mm"),
            "Name": st.column_config.TextColumn(width="medium"),
        },
    )
