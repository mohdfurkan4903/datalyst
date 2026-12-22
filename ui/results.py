import logging

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

from ui.charts import ChartSpec, choose_chart, drawable, unique_names
from ui.session import call, client, is_admin, succeeded
from ui.traces import show_query, show_trace

logger = logging.getLogger(__name__)


def result_frame(result: dict) -> pd.DataFrame:
    rows = drawable(result["rows"])
    return pd.DataFrame(rows, columns=unique_names(result["columns"]))


def show_result(result: dict | None, key: str) -> None:
    if not result:
        return
    frame = result_frame(result)
    rows = drawable(result["rows"])
    spec = choose_chart(list(frame.columns), rows)
    if spec.kind == "metric":
        st.metric(spec.y[0].replace("_", " ").title(), _format(frame.iloc[0, 0]))
        return
    figure = _figure(frame, spec)
    if figure is not None:
        chart_tab, table_tab = st.tabs(["Chart", "Table"])
        with chart_tab:
            st.plotly_chart(figure, width="stretch", key=f"chart-{key}")
        with table_tab:
            _table(frame, result, key)
    else:
        _table(frame, result, key)


def _figure(frame: pd.DataFrame, spec: ChartSpec) -> go.Figure | None:
    if spec.kind not in ("line", "bar") or len(frame) < 2:
        return None
    draw = px.line if spec.kind == "line" else px.bar
    y = spec.y[0] if len(spec.y) == 1 else spec.y
    try:
        figure = draw(frame, x=spec.x, y=y, color=spec.color)
    except Exception:
        # The table still answers the question. An error here would take the rest
        # of the chat, and its question box, down with it.
        logger.warning("Could not draw a chart of an answer", exc_info=True)
        return None
    if spec.kind == "line":
        figure.update_traces(mode="lines+markers")
    figure.update_layout(margin={"l": 10, "r": 10, "t": 10, "b": 10}, height=360)
    return figure


NOTED = "Got it. I'll follow this for the rest of this chat."


def show_answer(answer: dict, key: str) -> None:
    for note in answer.get("memory_notes", []):
        st.caption(f"🧠 {note}")
    if answer.get("noted"):
        st.success(NOTED)
    elif answer.get("rewritten_question"):
        st.caption(f"Interpreted as: {answer['rewritten_question']}")
    if answer.get("error"):
        if answer["error"].startswith("Declined"):
            st.warning(answer["error"])
        else:
            st.error(answer["error"])
    show_result(answer.get("result"), key)
    if answer.get("query"):
        with st.expander("Query and details"):
            show_query(answer["query"])
            details = [
                f"{answer.get('attempts', 0)} attempt(s)",
                f"{answer.get('duration_ms', 0) / 1000:.1f} s",
            ]
            if answer.get("tables"):
                details.append("tables: " + ", ".join(answer["tables"]))
            st.caption(" · ".join(details))
    if answer.get("id") and not answer.get("noted"):
        feedback_bar(answer["id"], key, can_promote=bool(answer.get("result")))
    if answer.get("trace_id"):
        trace_toggle(answer["trace_id"], key)


def trace_toggle(trace_id: str, key: str) -> None:
    """The trace of an answer, opened on request: it is one more API call."""
    if st.toggle("Show how it was answered", key=f"trace-toggle-{key}"):
        show_trace(trace_id, f"answer-{key}")


def feedback_bar(entry_id: int, key: str, can_promote: bool) -> None:
    given = st.session_state.setdefault("feedback", {})
    # A row that wraps: columns would cut the labels off in a narrow window.
    bar = st.container(horizontal=True, vertical_alignment="center")
    for value, icon, hint in (
        (1, "👍 Correct", "This answer is right"),
        (-1, "👎 Wrong", "This answer is wrong"),
    ):
        clicked = bar.button(icon, key=f"feedback-{value}-{key}", help=hint)
        if clicked and succeeded(lambda v=value: client().feedback(entry_id, v)):
            given[entry_id] = value
    if (
        is_admin()
        and can_promote
        and bar.button(
            "Save as example",
            key=f"promote-{key}",
            help="Reuse this query for similar questions",
        )
    ):
        call(lambda: client().promote(entry_id), "Saved as a verified example")
    if entry_id in given:
        bar.caption("Thanks, feedback saved.", width="content")


def _table(frame: pd.DataFrame, result: dict, key: str) -> None:
    st.dataframe(frame, width="stretch", hide_index=True, key=f"table-{key}")
    note = f"{result['row_count']} row(s) in {result.get('elapsed_ms', 0):.0f} ms"
    if result.get("truncated"):
        note += " · truncated"
    bar = st.container(
        horizontal=True,
        horizontal_alignment="distribute",
        vertical_alignment="center",
    )
    bar.caption(note, width="content")
    bar.download_button(
        "Download CSV",
        frame.to_csv(index=False).encode(),
        file_name="datalyst-result.csv",
        mime="text/csv",
        key=f"csv-{key}",
    )


def _format(value) -> str:
    if isinstance(value, float):
        return f"{value:,.2f}"
    if isinstance(value, int):
        return f"{value:,}"
    return str(value)
