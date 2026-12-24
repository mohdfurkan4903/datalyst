import html
import logging
import re

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import plotly.io
import streamlit as st

from ui.charts import (
    NOT_FINITE,
    ChartSpec,
    choose_chart,
    drawable,
    laid_out,
    moment,
    unique_names,
)
from ui.design import count, plain, written
from ui.session import call, client, is_admin
from ui.speech import chart_sentence, more_rows, speak, spoken_answer
from ui.traces import show_query, show_trace

logger = logging.getLogger(__name__)

# Plotly would pick orjson when it is installed. Charts always use Python's own writer.
plotly.io.json.config.default_engine = "json"

RESULTS_KEPT = 20
# Not "-5" or "+47 123 456": a sign before a number is no formula.
_FORMULA = re.compile(r"[=@\t\r]|[+-](?![\d\s().,-]*$|Infinity$)")
NAME_SHOWN = 30


def result_frame(result: dict) -> pd.DataFrame:
    rows = drawable(result["rows"])
    return pd.DataFrame(rows, columns=unique_names(result["columns"]))


def csv_file(result: dict) -> bytes:
    """The rows as CSV. Excel runs a cell that starts like a formula, and the text
    can come from anyone who filled in a form: a quote in front keeps it text."""

    def safe(value):
        if isinstance(value, str) and _FORMULA.match(value):
            return f"'{value}"
        return value

    frame = result_frame(laid_out(result))
    frame = frame.astype(object).map(safe).rename(columns=safe)
    return frame.to_csv(index=False).encode()


def show_result(result: dict | None, key: str) -> None:
    if not result:
        return
    result = laid_out(result)
    frame = result_frame(result)
    rows = drawable(result["rows"])
    spec = choose_chart(list(frame.columns), rows)
    if spec.kind == "metric":
        st.metric(plain(_words(spec.y[0])), _format(frame.iloc[0, 0]))
        return
    figure = _figure(frame, spec)
    if figure is not None:
        if said := chart_sentence(result):
            st.text(said)  # not Markdown: it holds values from the database
        chart_tab, table_tab = st.tabs(["Chart", "Table"])
        with chart_tab:
            st.plotly_chart(
                figure,
                width="stretch",
                key=f"chart-{key}",
                config={"displayModeBar": False},
            )
            if result.get("truncated"):
                st.caption(_rows_note(result))
        with table_tab:
            _table(frame, result, key)
    else:
        _table(frame, result, key)


def _figure(frame: pd.DataFrame, spec: ChartSpec) -> go.Figure | None:
    if spec.kind not in ("line", "bar") or len(frame) < 2:
        return None
    line = spec.kind == "line"
    draw = px.line if line else px.bar
    y = spec.y[0] if len(spec.y) == 1 else spec.y
    try:
        frame, axis = _placed(frame.copy(), spec)
        for name in spec.y:  # there is no place for "NaN" or "Infinity"
            frame[name] = frame[name].where(~frame[name].isin(NOT_FINITE), None)
            frame[name] = pd.to_numeric(frame[name])
        figure = draw(frame, x=spec.x, y=y, color=spec.color)
    except Exception:
        # The table still answers the question. An error here would take the rest
        # of the chat, and its question box, down with it.
        logger.warning("Could not draw a chart of an answer", exc_info=True)
        return None
    if line:
        figure.update_traces(
            mode="lines+markers", line={"width": 2}, marker={"size": 8}
        )
    else:
        figure.update_traces(marker={"cornerradius": 4})
        # Two measures side by side: on top of each other they'd look added up.
        figure.update_layout(barmode="group" if len(spec.y) > 1 else "relative")
    several = len(spec.y) > 1
    figure.for_each_trace(
        lambda t: t.update(name=_words(t.name) if several else _short_name(t.name))
    )
    figure.update_layout(
        margin={"l": 8, "r": 8, "t": 16, "b": 8},
        height=340,
        bargap=0.35,
        hovermode="x unified" if line else "closest",
        legend={"orientation": "h", "y": 1.02, "yanchor": "bottom", "title": None},
    )
    figure.update_xaxes(title=_words(spec.x or ""), showgrid=False, **axis)
    figure.update_yaxes(title=None if several else _words(spec.y[0]))
    return figure


def _placed(frame: pd.DataFrame, spec: ChartSpec) -> tuple[pd.DataFrame, dict]:
    """The rows as they go along the chart, and how its axis is labelled."""

    def named(value) -> str:
        # A row without a name would silently be left out.
        return "(empty)" if pd.isna(value) else _literal(str(value))

    if spec.color:
        frame[spec.color] = frame[spec.color].map(named)
    if spec.kind == "bar":
        frame[spec.x] = frame[spec.x].map(named)
        # Shop "101" is a name, not a number. Long names would leave no room.
        places = list(dict.fromkeys(frame[spec.x]))
        return frame, {
            "type": "category",
            "tickvals": places,
            "ticktext": [_short_name(place) for place in places],
        }
    # In time order, whatever order the rows came in.
    frame[spec.x] = frame[spec.x].map(moment)
    frame = frame.dropna(subset=[spec.x]).sort_values(spec.x, kind="stable")
    if len(frame) and frame[spec.x].str.fullmatch(r"\d{4}").all():
        years = frame[spec.x] = frame[spec.x].astype(int)
        span = int(years.max() - years.min())
        # Whole years only: no 2,024.5 between two.
        return frame, {"tickformat": "d", "dtick": max(1, -(-span // 12))}
    return frame, {}


def _literal(text: str) -> str:
    """Plotly draws tags such as <b> in a name; show them as they are."""
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _short_name(name: str | None) -> str:
    text = html.unescape(name or "")
    if len(text) > NAME_SHOWN:
        text = f"{text[: NAME_SHOWN - 1].rstrip()}…"
    return _literal(text)


def _words(name: str) -> str:
    """A column name as people write it: total_revenue is "Total revenue"."""
    words = " ".join(name.replace("_", " ").split())
    return words[:1].upper() + words[1:]


NOTED = "Got it. I'll follow this for the rest of this chat."


TOO_SLOW = ("maximum execution time", "and was stopped")


def show_failure(error: str) -> None:
    """Why there is no answer: what to do about it first, then the reason."""
    if error.startswith("Declined"):
        reason = error.removeprefix("Declined").lstrip(": ")
        st.info(written(reason[:1].upper() + reason[1:]))
    elif any(words in error for words in TOO_SLOW):
        st.error(
            "This took too long and was stopped. Try a narrower question, such as a "
            "shorter period."
        )
    elif error.startswith(("The AI model", "The database can't be reached")):
        st.error(written(error))
    else:
        st.error(
            "I couldn't answer this. Try asking it another way.\n\n"
            f":small[{written(error)}]"
        )


def reworded(asked: str | None, rewritten: str | None) -> bool:
    """Whether the question was understood in other words than it was asked."""

    def words(text: str | None) -> list[str]:
        return re.findall(r"\w+", (text or "").casefold())

    return bool(rewritten) and words(asked) != words(rewritten)


def show_answer(answer: dict, key: str) -> None:
    for note in answer.get("memory_notes", []):
        st.caption(f":material/bookmark: {written(note)}")
    if answer.get("noted"):
        st.write(NOTED)
    elif reworded(answer.get("question"), answer.get("rewritten_question")):
        st.caption(f"Interpreted as: {written(answer['rewritten_question'])}")
    if answer.get("error"):
        show_failure(answer["error"])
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
            lambda v=value: client().questions.feedback(entry_id, v) or True,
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
        lambda: csv_file(result),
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
        details.append(count(answer["attempts"], "attempt"))
    if "duration_ms" in answer:
        details.append(f"{answer['duration_ms'] / 1000:.1f} s")
    if answer.get("tables"):
        details.append("Tables looked at: " + ", ".join(answer["tables"]))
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
        call(
            lambda: client().questions.promote(entry_id), "Saved as a verified example"
        )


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


_MOMENT = re.compile(
    r"(\d{4}-\d{2}-\d{2})[T ](\d{2}:\d{2}:\d{2})(?:\.\d+)?(Z|[+-]\d{2}:?\d{2})?"
)


def readable_times(frame: pd.DataFrame) -> pd.DataFrame:
    """Times as people read them: without the T and fractions of a second, and
    only the day where every time is midnight. The CSV keeps them as they are."""
    shown = frame.copy()
    for name in frame.columns:
        found = [_MOMENT.fullmatch(v) if isinstance(v, str) else v for v in frame[name]]
        times = [m for m in found if isinstance(m, re.Match)]
        if not times or any(
            m is None and isinstance(v, str)
            for m, v in zip(found, frame[name], strict=True)
        ):
            continue
        days = all(m[2] == "00:00:00" and not m[3] for m in times)
        shown[name] = [
            (m[1] if days else f"{m[1]} {m[2]}{_zone(m[3])}")
            if isinstance(m, re.Match)
            else m
            for m in found
        ]
    return shown


def _zone(offset: str | None) -> str:
    if not offset:
        return ""
    return " UTC" if offset in ("Z", "+00:00", "+0000") else f" {offset}"


def _table(frame: pd.DataFrame, result: dict, key: str) -> None:
    st.dataframe(
        readable_times(frame), width="stretch", hide_index=True, key=f"table-{key}"
    )
    st.caption(_rows_note(result))


def _rows_note(result: dict) -> str:
    note = count(result["row_count"], "row")
    if more_rows(result):
        return f"Only the first {note}; there are more. Ask for a total or a filter."
    if result.get("truncated"):
        return f"{note}. Long values are cut."
    return note


def _format(value) -> str:
    if isinstance(value, float):
        return f"{value:,.2f}"
    if isinstance(value, int):
        return f"{value:,}"
    return str(value)
