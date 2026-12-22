"""Show a trace: a timeline of its steps, what each step did, and its logs."""

import json
from dataclasses import dataclass
from datetime import datetime
from typing import Any

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from ui.session import call, client

STEP_LABELS = {
    "question": "Question",
    "query": "Query",
    "remember": "Check for things to remember",
    "agent rewrite": "Rewrite the question",
    "agent retrieve": "Find the relevant tables",
    "agent select": "Pick the tables",
    "agent generate": "Write the query",
    "agent validate": "Check the query",
    "agent execute": "Run the query",
    "agent heal": "Re-read changed tables",
}
KIND_COLORS = {
    "Operation": "#6c757d",
    "Step": "#4c78a8",
    "AI call": "#9c6ade",
    "Database query": "#2a9d8f",
    "Error": "#d62728",
}
OPERATIONS = {"question": "Question", "query": "Query", "job": "Background job"}
LEVEL_ICONS = {"WARNING": "🟡", "ERROR": "🔴", "CRITICAL": "🔴", "INFO": "⚪"}


@dataclass
class Step:
    span: dict
    depth: int
    offset_ms: float

    @property
    def kind(self) -> str:
        return span_kind(self.span)

    @property
    def label(self) -> str:
        return step_label(self.span)


def show_query(query: str, wrap: bool = False) -> None:
    """A query as code: MongoDB's are written as in its JavaScript shell."""
    mongo = query.lstrip().startswith("db.")
    st.code(query, language="javascript" if mongo else "sql", wrap_lines=wrap)


def span_kind(span: dict) -> str:
    attributes = span.get("attributes", {})
    if span.get("status") == "error":
        return "Error"
    if "gen_ai.operation.name" in attributes:
        return "AI call"
    if "db.query.text" in attributes:
        return "Database query"
    if "datalyst.operation" in attributes:
        return "Operation"
    return "Step"


def step_label(span: dict) -> str:
    name = span["name"]
    attributes = span.get("attributes", {})
    if "gen_ai.operation.name" in attributes:
        model = attributes.get("gen_ai.request.model") or ""
        return f"AI call {model}".strip()
    if "db.query.text" in attributes:
        return f"Database query ({attributes.get('db.system.name', 'sql')})"
    if name.startswith("job "):
        return f"Background job: {name[4:].replace('_', ' ')}"
    label = STEP_LABELS.get(name, name)
    if name == "agent generate" and attributes.get("datalyst.attempt"):
        label += f" (attempt {attributes['datalyst.attempt']})"
    return label


def ordered_steps(spans: list[dict]) -> list[Step]:
    """Spans as a tree, depth first and in time order, with start offsets."""
    if not spans:
        return []
    ids = {s["span_id"] for s in spans}
    children: dict[str | None, list[dict]] = {}
    for span in spans:
        parent = span.get("parent_span_id")
        children.setdefault(parent if parent in ids else None, []).append(span)
    start = min(_time(s["started_at"]) for s in spans)
    steps: list[Step] = []

    def visit(parent: str | None, depth: int) -> None:
        for span in sorted(children.get(parent, []), key=lambda s: s["started_at"]):
            offset = (_time(span["started_at"]) - start).total_seconds() * 1000
            steps.append(Step(span, depth, offset))
            visit(span["span_id"], depth + 1)

    visit(None, 0)
    return steps


def show_trace(trace_id: str, key: str) -> None:
    detail = call(lambda: client().trace(trace_id))
    if detail is None:
        return
    trace = detail["trace"]
    steps = ordered_steps(detail["spans"])
    _summary(trace)
    if steps:
        _timeline(steps, key)
        st.markdown("**Steps**")
        for index, step in enumerate(steps):
            _step(step, f"{key}-{index}")
    if detail["logs"]:
        st.markdown("**Log lines written meanwhile**")
        show_logs(detail["logs"], f"{key}-logs")
    st.caption(f"Trace id `{trace_id}`")


def pick_row(frame: pd.DataFrame, items: list, key: str, **options) -> Any:
    """A table to pick one row from; returns that row's item, or None.

    Streamlit remembers the picked row by its position, which means another item,
    or none, once the rows change. So the item itself is remembered, at the moment
    of the click, from the rows that were on screen. ``key`` must differ for each
    set of filters: other rows are another table, with nothing picked yet."""
    drawn = st.session_state.setdefault("drawn_rows", {})
    picked = st.session_state.setdefault("picked_rows", {})

    def remember() -> None:
        rows = st.session_state[key].selection.rows
        shown = drawn.get(key, [])
        picked[key] = shown[rows[0]] if rows and rows[0] < len(shown) else None

    event = st.dataframe(
        frame,
        width="stretch",
        hide_index=True,
        key=key,
        on_select=remember,
        selection_mode="single-row",
        **options,
    )
    name = key.split(":", 1)[0]
    for old in [k for k in drawn if k.split(":", 1)[0] == name and k != key]:
        drawn.pop(old)
        picked.pop(old, None)
    drawn[key] = items
    return picked.get(key) if event.selection.rows else None


def show_logs(logs: list[dict], key: str, with_trace: bool = False) -> dict | None:
    """A table of log lines; with ``with_trace``, the line picked by the user."""
    rows = [
        {
            "When (UTC)": _time(entry["created_at"]).replace(tzinfo=None),
            "Level": f"{LEVEL_ICONS.get(entry['level'], '⚪')} {entry['level']}",
            "Message": entry["message"],
            "Logger": entry["logger"],
            "Service": entry["service"],
            **({"Trace": entry.get("trace_id") or ""} if with_trace else {}),
        }
        for entry in logs
    ]
    columns = {
        "When (UTC)": st.column_config.DatetimeColumn(format="YYYY-MM-DD HH:mm:ss.SSS"),
        "Message": st.column_config.TextColumn(width="large"),
    }
    frame = pd.DataFrame(rows)
    if with_trace:
        return pick_row(frame, logs, key, column_config=columns)
    st.dataframe(
        frame, width="stretch", hide_index=True, key=key, column_config=columns
    )
    return None


def _summary(trace: dict) -> None:
    status = "✅ OK" if trace["status"] == "ok" else "⚠️ Failed"
    columns = st.columns(5)
    columns[0].metric("Status", status)
    columns[1].metric("Took", _duration(trace["duration_ms"]))
    columns[2].metric("AI calls", trace["llm_calls"])
    columns[3].metric(
        "Tokens (in / out)", f"{trace['input_tokens']:,} / {trace['output_tokens']:,}"
    )
    columns[4].metric("Database queries", trace["queries"])


def _timeline(steps: list[Step], key: str) -> None:
    labels = [
        f"{'  ' * step.depth}{step.label} ·{index}" for index, step in enumerate(steps)
    ]
    figure = go.Figure()
    for kind, color in KIND_COLORS.items():
        chosen = [i for i, step in enumerate(steps) if step.kind == kind]
        if not chosen:
            continue
        figure.add_trace(
            go.Bar(
                name=kind,
                orientation="h",
                y=[labels[i] for i in chosen],
                x=[max(steps[i].span["duration_ms"], 0.5) for i in chosen],
                base=[steps[i].offset_ms for i in chosen],
                marker_color=color,
                hovertemplate="%{y}<br>starts at %{base:.0f} ms, takes %{x:.0f} ms"
                "<extra></extra>",
            )
        )
    figure.update_yaxes(
        categoryorder="array",
        categoryarray=list(reversed(labels)),
        tickmode="array",
        tickvals=labels,
        ticktext=[label.rsplit(" ·", 1)[0] for label in labels],
    )
    figure.update_xaxes(title="milliseconds from the start")
    figure.update_layout(
        barmode="overlay",
        height=min(80 + 26 * len(steps), 900),
        margin={"l": 10, "r": 10, "t": 10, "b": 10},
        legend={"orientation": "h", "y": -0.15},
    )
    st.plotly_chart(figure, width="stretch", key=f"timeline-{key}")


def _step(step: Step, key: str) -> None:
    span = step.span
    attributes = dict(span.get("attributes", {}))
    icon = "⚠️ " if span["status"] == "error" else ""
    indent = "· " * step.depth
    title = f"{indent}{icon}{step.label} — {_duration(span['duration_ms'])}"
    with st.expander(title):
        if span.get("status_message"):
            st.error(span["status_message"])
        if step.kind in ("AI call",) or "gen_ai.operation.name" in attributes:
            _ai_call(attributes)
        elif "db.query.text" in attributes:
            show_query(attributes.pop("db.query.text"))
            rows = attributes.get("db.response.returned_rows")
            if rows is not None:
                st.caption(f"{rows:,} row(s) returned")
        else:
            _step_details(attributes)
        _exceptions(span)
        with st.popover("All attributes"):
            st.json(span.get("attributes", {}), expanded=True)


def _ai_call(attributes: dict) -> None:
    facts = [
        attributes.get("gen_ai.provider.name"),
        attributes.get("gen_ai.response.model")
        or attributes.get("gen_ai.request.model"),
    ]
    tokens_in = attributes.get("gen_ai.usage.input_tokens")
    tokens_out = attributes.get("gen_ai.usage.output_tokens")
    if tokens_in is not None or tokens_out is not None:
        facts.append(f"{tokens_in or 0:,} tokens in, {tokens_out or 0:,} out")
    if reasons := attributes.get("gen_ai.response.finish_reasons"):
        facts.append("finished: " + ", ".join(reasons))
    st.caption(" · ".join(str(f) for f in facts if f))
    sent = _messages(attributes.get("gen_ai.input.messages"))
    reply = _messages(attributes.get("gen_ai.output.messages"))
    if not sent and not reply:
        st.caption(
            "The messages are not kept. An admin can turn on "
            '"Record prompts" under Settings → Advanced.'
        )
        return
    for message in sent:
        st.markdown(f"**{message.get('role', 'message').title()}**")
        st.code(str(message.get("content", "")), language="markdown", wrap_lines=True)
    for message in reply:
        st.markdown("**Reply**")
        st.code(str(message.get("content", "")), language="markdown", wrap_lines=True)


def _step_details(attributes: dict) -> None:
    shown = {
        "datalyst.question": "Question",
        "datalyst.rewritten_question": "Rewritten as",
        "datalyst.search_terms": "Search terms",
        "datalyst.candidates": "Candidate tables",
        "datalyst.selected": "Picked tables",
        "datalyst.tables": "Tables given to the AI",
        "datalyst.error": "Problem found",
        "datalyst.status": "Outcome",
        "datalyst.row_count": "Rows",
        "datalyst.attempts": "Attempts",
        "datalyst.memory.notes": "Remembered",
        "datalyst.job.kind": "Job",
        "datalyst.job.attempt": "Attempt",
        "datalyst.job.followups": "Follow-up jobs",
        "datalyst.summary": "Target",
    }
    for name, label in shown.items():
        value = attributes.get(name)
        if value in (None, "", []):
            continue
        if isinstance(value, list):
            value = ", ".join(str(v) for v in value)
        st.markdown(f"**{label}:** {value}")
    if sql := attributes.get("datalyst.sql"):
        show_query(sql)


def _exceptions(span: dict) -> None:
    for event in span.get("events", []):
        if event.get("name") != "exception":
            continue
        attributes = event.get("attributes", {})
        st.markdown(f"**Exception:** `{attributes.get('exception.type', 'error')}`")
        if attributes.get("exception.message"):
            st.caption(attributes["exception.message"])
        if attributes.get("exception.stacktrace"):
            st.code(attributes["exception.stacktrace"], language="python")


def _messages(value: str | None) -> list[dict]:
    if not value:
        return []
    try:
        parsed = json.loads(value)
    except ValueError:
        return [{"role": "message", "content": value}]
    return parsed if isinstance(parsed, list) else [{"content": parsed}]


def _duration(ms: float) -> str:
    if ms >= 1000:
        return f"{ms / 1000:.1f} s"
    return f"{ms:.0f} ms"


def _time(value: str | datetime) -> datetime:
    if isinstance(value, datetime):
        return value
    return datetime.fromisoformat(value)
