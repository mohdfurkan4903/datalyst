import pandas as pd
import streamlit as st

from ui.design import local_time, nothing_yet, section, state_name, written
from ui.results import feedback_bar, reworded, trace_toggle
from ui.session import client, is_admin, needed, user_names
from ui.traces import show_query

FEEDBACK = {1: "Correct", -1: "Wrong"}


def render() -> None:
    sources = {s["id"]: s["name"] for s in needed(client().sources.all)}
    filters = st.columns([2, 2], vertical_alignment="bottom")
    names = ["All data", *sources.values()]
    chosen = filters[0].selectbox("Data", names)
    source_id = next((i for i, n in sources.items() if n == chosen), None)
    everyone = is_admin() and filters[1].toggle("Include everyone")

    entries = needed(
        lambda: client().questions.history(
            source_id=source_id, everyone=everyone or None, limit=100
        )
    )
    if not entries:
        filtered = source_id is not None or everyone
        nothing_yet("No questions match." if filtered else "No questions yet.")
        return

    who = user_names() if everyone else {}
    frame = pd.DataFrame(
        [
            {
                "When": local_time(e["created_at"]),
                **({"Person": who.get(e["user_id"], "—")} if everyone else {}),
                "Data": sources.get(e["source_id"], "—"),
                "Question": e["question"],
                "Status": state_name(e["status"]),
                "Feedback": FEEDBACK.get(e["feedback"], ""),
            }
            for e in entries
        ]
    )
    selection = st.dataframe(
        frame,
        width="stretch",
        hide_index=True,
        on_select="rerun",
        selection_mode="single-row",
        column_config={
            "When": st.column_config.DatetimeColumn(format="YYYY-MM-DD HH:mm")
        },
    )
    rows = selection.selection.rows if selection else []
    if not rows:
        st.caption("Select a question to see how it was answered.")
        return
    entry = entries[rows[0]]
    section(entry["question"])
    if reworded(entry["question"], entry.get("rewritten_question")):
        st.caption(f"Interpreted as: {written(entry['rewritten_question'])}")
    if entry.get("error"):
        st.warning(written(entry["error"]))
    if entry.get("sql"):
        show_query(entry["sql"])
    if entry["status"] != "noted":
        feedback_bar(
            entry["id"],
            f"history-{entry['id']}",
            can_promote=entry["status"] == "success",
        )
    if entry.get("trace_id"):
        trace_toggle(entry["trace_id"], f"history-{entry['id']}")
