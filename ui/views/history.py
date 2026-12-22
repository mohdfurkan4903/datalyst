import pandas as pd
import streamlit as st

from ui.results import feedback_bar, trace_toggle
from ui.session import call, client, is_admin, user_names
from ui.traces import show_query

STATUS_ICONS = {"success": "✅", "declined": "🚫", "error": "⚠️", "noted": "📝"}
FEEDBACK_ICONS = {1: "👍", -1: "👎"}


def render() -> None:
    st.title("History")
    sources = {s["id"]: s["name"] for s in call(client().sources) or []}
    filters = st.columns([2, 2])
    names = ["All sources", *sources.values()]
    chosen = filters[0].selectbox("Source", names)
    source_id = next((i for i, n in sources.items() if n == chosen), None)
    everyone = is_admin() and filters[1].toggle("Everyone's questions")

    entries = (
        call(
            lambda: client().history(
                source_id=source_id, everyone=everyone or None, limit=100
            )
        )
        or []
    )
    if not entries:
        filtered = source_id is not None or everyone
        st.info("No questions match." if filtered else "No questions yet.")
        return

    who = user_names() if everyone else {}
    frame = pd.DataFrame(
        [
            {
                "When (UTC)": pd.to_datetime(e["created_at"]).tz_convert(None),
                **({"User": who.get(e["user_id"], "—")} if everyone else {}),
                "Source": sources.get(e["source_id"], "—"),
                "Question": e["question"],
                "Status": f"{STATUS_ICONS.get(e['status'], '')} {e['status']}",
                "Feedback": FEEDBACK_ICONS.get(e["feedback"], ""),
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
            "When (UTC)": st.column_config.DatetimeColumn(format="YYYY-MM-DD HH:mm")
        },
    )
    rows = selection.selection.rows if selection else []
    if not rows:
        st.caption("Select a question to see how it was answered.")
        return
    entry = entries[rows[0]]
    st.subheader(entry["question"])
    if entry.get("rewritten_question"):
        st.caption(f"Interpreted as: {entry['rewritten_question']}")
    if entry.get("error"):
        st.warning(entry["error"])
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
