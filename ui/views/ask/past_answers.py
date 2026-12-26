"""The questions and answers a chat already had when it was opened."""

import streamlit as st

from ui.design import count, written
from ui.results import answer_actions, keep_result, show_failure, show_result, show_text
from ui.session import call, client
from ui.views.ask.bubble import bubble

# It may count for this chat only or for all of them: that isn't kept.
NOTED_THEN = "Noted."


def show_past_answer(entry: dict) -> None:
    key = f"past-{entry['id']}"
    is_success, is_noted = entry["status"] == "success", entry["status"] == "noted"
    with bubble("user"):
        st.markdown(written(entry["question"]))
    with bubble("assistant"):
        if is_noted:
            st.write(NOTED_THEN)
        if entry.get("error"):
            show_failure(entry["error"])
        if text := entry.get("text"):
            show_text(text)
        result = st.session_state.get("kept_results", {}).get(entry["id"])
        if result is not None:
            # Someone clicked to see it, so one value is shown even if the text has it.
            said = text if len(result["rows"]) > 1 else None
            show_result(result, key, entry["question"], entry.get("sql"), said)
        elif entry.get("sql") and is_success:
            _result_button(entry)
        answer = {
            "id": entry["id"],
            "question": entry["question"],
            "query": entry.get("sql"),
            "text": text,
            "result": result,
            "trace_id": entry.get("trace_id"),
            "noted": is_noted,
        }
        answer_actions(answer, key, can_promote=is_success, given=entry.get("feedback"))


def _result_button(entry: dict) -> None:
    """Only the query was saved: a click runs it again."""
    rows = count(entry.get("row_count") or 0, "row")
    if not st.button(
        f"Show the result ({rows})",
        icon=":material/table_chart:",
        key=f"rerun-{entry['id']}",
    ):
        return
    result = call(lambda: client().questions.run_sql(entry["source_id"], entry["sql"]))
    if result is not None:
        keep_result(entry["id"], result)
        st.rerun()
