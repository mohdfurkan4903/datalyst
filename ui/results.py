import logging

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

from ui.charts import ChartSpec, choose_chart, drawable, unique_names
from ui.session import call, client, is_admin
from ui.speech import chart_sentence, speak, spoken_answer
from ui.traces import show_query, show_trace

logger = logging.getLogger(__name__)

RESULTS_KEPT = 20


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
        if said := chart_sentence(result):
            st.text(said)  # not Markdown: it holds values from the database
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
    answer_actions(answer, key, can_promote=bool(answer.get("result")))


def keep_result(entry_id: int | None, result: dict | None) -> None:
    """Remember what an answer showed, so its chat can be opened again without
    running the query again. Only the latest: results can be large."""
    if entry_id is None or result is None:
        return
    kept = st.session_state.setdefault("kept_results", {})
    kept.pop(entry_id, None)
    kept[entry_id] = result
    while len(kept) > RESULTS_KEPT:
        kept.pop(next(iter(kept)))


def answer_actions(
    answer: dict, key: str, *, can_promote: bool, given: int | None = None
) -> None:
    """The row of icons under an answer. ``given`` is feedback saved earlier."""
    entry_id = answer.get("id")
    rated = entry_id is not None and not answer.get("noted")
    result = answer.get("result")
    with st.container(
        key=f"icons-{key}", horizontal=True, gap="small", vertical_alignment="center"
    ):
        if rated:
            _feedback(entry_id, key, given)
        if result or answer.get("error") or answer.get("memory_notes"):
            _listen(answer, key)
        if result:
            _icon_download(result, key)
        if answer.get("query") or answer.get("trace_id"):
            with st.popover(
                "Query and details",
                icon=":material/more_horiz:",
                type="tertiary",
                help="Query and details",
                key=f"more-{key}-{st.session_state.get('menus_closed', 0)}",
            ):
                _details(answer, key, can_promote and rated)


def _feedback(entry_id: int, key: str, given: int | None) -> None:
    saved = st.session_state.setdefault("feedback", {})
    current = saved.get(entry_id, given)
    for value, name, icon, hint in (
        (1, "Correct", "thumb_up", "This answer is right"),
        (-1, "Wrong", "thumb_down", "This answer is wrong"),
    ):
        chosen = current == value
        clicked = st.button(
            name,
            icon=f":material/{icon}:",
            key=f"feedback-{value}-{key}",
            help=f"{hint} (your feedback)" if chosen else hint,
            type="secondary" if chosen else "tertiary",
        )
        if clicked and call(
            lambda v=value: client().feedback(entry_id, v) or True,
            "Thanks, feedback saved",
        ):
            saved[entry_id] = value
            st.rerun()


def _listen(answer: dict, key: str) -> None:
    if st.button(
        "Listen",
        icon=":material/volume_up:",
        key=f"listen-{key}",
        help="Listen to a short summary",
        type="tertiary",
    ):
        st.session_state.listening = key
        speak(spoken_answer(answer))
    if st.session_state.pop("stop_listening", False):
        speak("")
    if st.session_state.get("listening") == key:
        st.button(
            "Stop",
            icon=":material/stop_circle:",
            key=f"stop-{key}",
            help="Stop reading",
            type="tertiary",
            on_click=_stop_listening,
        )


def _stop_listening() -> None:
    st.session_state.listening = None
    st.session_state.stop_listening = True


def _icon_download(result: dict, key: str) -> None:
    st.download_button(
        "Download CSV",
        # Made on the click: most answers are never downloaded.
        lambda: result_frame(result).to_csv(index=False).encode(),
        icon=":material/download:",
        file_name="datalyst-result.csv",
        mime="text/csv",
        key=f"csv-{key}",
        help="Download CSV",
        type="tertiary",
        on_click="ignore",
    )


def _details(answer: dict, key: str, can_promote: bool) -> None:
    if answer.get("query"):
        show_query(answer["query"], wrap=True)
    details = []
    if "attempts" in answer:
        details.append(f"{answer['attempts']} attempt(s)")
    if "duration_ms" in answer:
        details.append(f"{answer['duration_ms'] / 1000:.1f} s")
    if answer.get("tables"):
        details.append("tables: " + ", ".join(answer["tables"]))
    if details:
        st.caption(" · ".join(details))
    if answer.get("trace_id") and st.button(
        "How it was answered",
        icon=":material/account_tree:",
        key=f"trace-{key}",
        on_click=_close_menus,
    ):
        _trace_window(answer["trace_id"], key)
    if is_admin() and can_promote:
        _promote_button(answer["id"], key)


@st.dialog("How it was answered", width="large")
def _trace_window(trace_id: str, key: str) -> None:
    show_trace(trace_id, f"answer-{key}")


def _close_menus() -> None:
    # A menu stays open, over the window it opened, until it is another widget.
    st.session_state.menus_closed = st.session_state.get("menus_closed", 0) + 1


def _promote_button(entry_id: int, key: str) -> None:
    if st.button(
        "Save as example",
        icon=":material/bookmark_add:",
        key=f"promote-{key}",
        help="Reuse this query for similar questions",
        on_click=_close_menus,
    ):
        call(lambda: client().promote(entry_id), "Saved as a verified example")


def trace_toggle(trace_id: str, key: str) -> None:
    """The trace of an answer, opened on request: it is one more API call."""
    if st.toggle("Show how it was answered", key=f"trace-toggle-{key}"):
        show_trace(trace_id, f"answer-{key}")


def feedback_bar(
    entry_id: int, key: str, can_promote: bool, given: int | None = None
) -> None:
    with st.container(key=f"icons-{key}", horizontal=True, vertical_alignment="center"):
        _feedback(entry_id, key, given)
    if is_admin() and can_promote:
        _promote_button(entry_id, key)


def _table(frame: pd.DataFrame, result: dict, key: str) -> None:
    st.dataframe(frame, width="stretch", hide_index=True, key=f"table-{key}")
    note = f"{result['row_count']} row(s) in {result.get('elapsed_ms', 0):.0f} ms"
    if result.get("truncated"):
        note += " · truncated"
    st.caption(note)


def _format(value) -> str:
    if isinstance(value, float):
        return f"{value:,.2f}"
    if isinstance(value, int):
        return f"{value:,}"
    return str(value)
