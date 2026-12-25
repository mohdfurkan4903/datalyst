import pandas as pd
import streamlit as st

from ui.design import local_time, nothing_yet
from ui.session import client, needed, user_names
from ui.traces import OPERATIONS, pick_row, show_trace
from ui.views.traces.filters import STATUS, Filters, choose_filters

CHANNELS = {"web": "Web app", "mcp": "AI tool (MCP)", "worker": "Worker"}
MOST_TRACES = 200
UNKNOWN = "—"


def render() -> None:
    st.caption(
        "How each question was answered: every step, AI call and database query, "
        "with its timing and the log lines written meanwhile."
    )
    sources = needed(client().sources.all)
    filters = choose_filters()
    traces = _load_traces(filters)
    linked = st.query_params.get("trace")
    if not traces and not linked:
        nothing_yet(
            "No traces match."
            if any(filters)
            else "No traces yet. Ask a question and its trace appears here."
        )
        return
    picked = _pick_trace(traces, filters, sources) if traces else None
    trace_id = picked or linked
    if not trace_id:
        st.caption("Select a row to see its steps.")
        return
    st.divider()
    show_trace(trace_id, f"trace-{trace_id}")


def _load_traces(filters: Filters) -> list[dict]:
    return needed(
        lambda: client().activity.traces(
            operation=filters.operation,
            status=filters.status,
            search=filters.search or None,
            everyone=filters.everyone or None,
            limit=MOST_TRACES,
        )
    )


def _pick_trace(
    traces: list[dict], filters: Filters, sources: list[dict]
) -> str | None:
    """The traces in a table; returns the id of the one that was picked."""
    source_names = {source["id"]: source["name"] for source in sources}
    rows = [_row(trace, source_names) for trace in traces]
    frame = pd.DataFrame(rows)
    if filters.everyone:
        names = user_names()
        people = [names.get(trace["user_id"], UNKNOWN) for trace in traces]
        frame.insert(2, "Person", people)
    return pick_row(
        frame,
        [trace["trace_id"] for trace in traces],
        f"traces:{tuple(filters)}",
        column_config={
            "When": st.column_config.DatetimeColumn(format="YYYY-MM-DD HH:mm:ss"),
            "Summary": st.column_config.TextColumn(width="large"),
        },
    )


def _row(trace: dict, source_names: dict[int, str]) -> dict:
    operation, status = trace["operation"], trace["status"]
    channel = trace.get("channel")
    return {
        "When": local_time(trace["started_at"]),
        "What": OPERATIONS.get(operation, operation),
        "Via": CHANNELS.get(channel, channel),
        "Summary": trace["summary"] or trace["name"],
        "Data": source_names.get(trace["source_id"], UNKNOWN),
        "Status": STATUS.get(status, status),
        "Took (s)": round(trace["duration_ms"] / 1000, 2),
        "AI calls": trace["llm_calls"],
        "Tokens": trace["input_tokens"] + trace["output_tokens"],
        "Queries": trace["queries"],
    }
