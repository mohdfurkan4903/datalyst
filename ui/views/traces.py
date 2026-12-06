import pandas as pd
import streamlit as st

from ui.session import call, client, is_admin
from ui.traces import OPERATIONS, show_logs, show_trace

STATUS = {"ok": "✅ OK", "error": "⚠️ Failed"}
CHANNELS = {"web": "Web app", "mcp": "AI tool (MCP)", "worker": "Worker"}
LEVELS = ["INFO", "WARNING", "ERROR"]


def render() -> None:
    st.title("Traces")
    st.caption(
        "How each question was answered: every step, AI call and database query, "
        "with its timing and the log lines written meanwhile."
    )
    if not is_admin():
        _traces()
        return
    traces_tab, logs_tab = st.tabs(["Traces", "Logs"])
    with traces_tab:
        _traces()
    with logs_tab:
        _logs()


def _traces() -> None:
    sources = {s["id"]: s["name"] for s in call(client().sources) or []}
    kinds = ["question", "query", "job"] if is_admin() else ["question", "query"]
    filters = st.columns([2, 2, 3, 2])
    operation = filters[0].selectbox(
        "What",
        [None, *kinds],
        format_func=lambda k: "Everything" if k is None else OPERATIONS[k] + "s",
    )
    status = filters[1].selectbox(
        "Status",
        [None, "ok", "error"],
        format_func=lambda s: "Any" if s is None else STATUS[s],
    )
    search = filters[2].text_input("Search", placeholder="words in the question or SQL")
    everyone = is_admin() and filters[3].toggle(
        "Everyone's",
        value=operation == "job",
        help="Background jobs belong to no user.",
    )
    traces = (
        call(
            lambda: client().traces(
                operation=operation,
                status=status,
                search=search.strip() or None,
                everyone=everyone or None,
                limit=200,
            )
        )
        or []
    )
    linked = st.query_params.get("trace")
    if not traces and not linked:
        st.info(
            "No traces yet. Ask a question and its trace appears here."
            if not everyone
            else "No traces match."
        )
        return

    selection = None
    if traces:
        frame = pd.DataFrame(
            [
                {
                    "When (UTC)": pd.to_datetime(t["started_at"]).tz_convert(None),
                    "What": OPERATIONS.get(t["operation"], t["operation"]),
                    "Via": CHANNELS.get(t.get("channel"), t.get("channel")),
                    "Summary": t["summary"] or t["name"],
                    "Source": sources.get(t["source_id"], "—"),
                    "Status": STATUS.get(t["status"], t["status"]),
                    "Took (s)": round(t["duration_ms"] / 1000, 2),
                    "AI calls": t["llm_calls"],
                    "Tokens": t["input_tokens"] + t["output_tokens"],
                    "Queries": t["queries"],
                }
                for t in traces
            ]
        )
        selection = st.dataframe(
            frame,
            width="stretch",
            hide_index=True,
            on_select="rerun",
            selection_mode="single-row",
            key="traces-table",
            column_config={
                "When (UTC)": st.column_config.DatetimeColumn(
                    format="YYYY-MM-DD HH:mm:ss"
                ),
                "Summary": st.column_config.TextColumn(width="large"),
            },
        )
    rows = selection.selection.rows if selection else []
    chosen = traces[rows[0]]["trace_id"] if rows else linked
    if not chosen:
        st.caption("Select a row to see its steps.")
        return
    st.divider()
    show_trace(chosen, f"trace-{chosen}")


def _logs() -> None:
    st.caption(
        "Warnings and errors from the API and workers, and every line written "
        "while a trace was recorded. Kept as long as traces (Settings → Tracing)."
    )
    filters = st.columns([2, 2, 4])
    level = filters[0].selectbox("At least", LEVELS, index=1)
    service = filters[1].selectbox(
        "From",
        [None, "datalyst-api", "datalyst-worker"],
        format_func=lambda s: "API and workers" if s is None else s,
    )
    search = filters[2].text_input("Search the messages", key="log-search")
    if st.button("Refresh", key="logs-refresh"):
        st.rerun()
    logs = (
        call(
            lambda: client().logs(
                level=level, service=service, search=search.strip() or None, limit=500
            )
        )
        or []
    )
    if not logs:
        st.info("No log lines match.")
        return
    picked = show_logs(logs, "logs-table", with_trace=True)
    if picked is None:
        st.caption("Select a line to see the whole message and its trace.")
        return
    st.code(picked["message"], language="text", wrap_lines=True)
    if picked.get("trace_id"):
        show_trace(picked["trace_id"], f"log-trace-{picked['trace_id']}")
