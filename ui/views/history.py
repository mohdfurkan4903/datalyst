from typing import Any

import pandas as pd
import streamlit as st

from ui.design import local_time, nothing_yet, section, state_name, written
from ui.results import feedback_bar, reworded, trace_toggle
from ui.session import client, is_admin, needed, user_names
from ui.traces import show_query
from ui.views.paging import Pages

PAGE = 100
FEEDBACK = {1: "Correct", -1: "Wrong"}


def render() -> None:
    sources = {source["id"]: source["name"] for source in needed(client().sources.all)}
    source_id, everyone = _filters(sources)
    pages = Pages("history", (source_id, everyone), PAGE)
    entries = pages.load(
        lambda **part: client().questions.history(
            source_id=source_id, everyone=everyone or None, **part
        )
    )
    if not entries and pages.is_first:
        is_filtered = source_id is not None or everyone
        nothing_yet("No questions match." if is_filtered else "No questions yet.")
        return
    chosen = _choose_from_table(_table(entries, sources, everyone), pages.key)
    pages.buttons()
    if chosen is None:
        st.caption("Select a question to see how it was answered.")
        return
    _show_answer(entries[chosen])


def _filters(sources: dict[int, str]) -> tuple[int | None, bool]:
    """The source to show, None for all, and whether to show everyone's questions."""
    left, right = st.columns([2, 2], vertical_alignment="bottom")
    chosen = left.selectbox("Data", ["All data", *sources.values()])
    source_id = next((id_ for id_, name in sources.items() if name == chosen), None)
    everyone = is_admin() and right.toggle("Include everyone")
    return source_id, everyone


def _table(
    entries: list[dict[str, Any]], sources: dict[int, str], everyone: bool
) -> pd.DataFrame:
    table = pd.DataFrame(
        {
            "When": local_time(entry["created_at"]),
            "Data": sources.get(entry["source_id"], "—"),
            "Question": entry["question"],
            "Status": state_name(entry["status"]),
            "Feedback": FEEDBACK.get(entry["feedback"], ""),
        }
        for entry in entries
    )
    if everyone:
        names = user_names()
        people = [names.get(entry["user_id"], "—") for entry in entries]
        table.insert(1, "Person", people)
    return table


def _choose_from_table(table: pd.DataFrame, key: str) -> int | None:
    """The number of the chosen row."""
    state = st.dataframe(
        table,
        width="stretch",
        hide_index=True,
        on_select="rerun",
        selection_mode="single-row",
        key=f"history-{key}",
        column_config={
            "When": st.column_config.DatetimeColumn(format="YYYY-MM-DD HH:mm")
        },
    )
    rows = state.selection.rows if state else []
    return rows[0] if rows else None


def _show_answer(entry: dict[str, Any]) -> None:
    key = f"history-{entry['id']}"
    section(entry["question"])
    if reworded(entry["question"], entry.get("rewritten_question")):
        st.caption(f"Interpreted as: {written(entry['rewritten_question'])}")
    if entry.get("error"):
        st.warning(written(entry["error"]))
    if entry.get("text"):
        st.markdown(written(entry["text"]))
    if entry.get("sql"):
        show_query(entry["sql"])
    if entry["status"] != "noted":
        can_promote = entry["status"] == "success"
        feedback_bar(entry["id"], key, can_promote=can_promote)
    if entry.get("trace_id"):
        trace_toggle(entry["trace_id"], key)
