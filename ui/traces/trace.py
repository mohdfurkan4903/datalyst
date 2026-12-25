import streamlit as st

from ui.session import call, client
from ui.traces.logs import show_logs
from ui.traces.spans import duration_text
from ui.traces.step_details import show_step
from ui.traces.steps import ordered_steps
from ui.traces.timeline import show_timeline


def show_trace(trace_id: str, key: str) -> None:
    detail = call(lambda: client().activity.trace(trace_id))
    if detail is None:
        return
    steps = ordered_steps(detail["spans"])
    _show_summary(detail["trace"])
    if steps:
        show_timeline(steps, key)
        st.markdown("**Steps**")
        for step in steps:
            show_step(step)
    if detail["logs"]:
        st.markdown("**Log lines written meanwhile**")
        show_logs(detail["logs"], f"{key}-logs")
    st.caption(f"Trace id `{trace_id}`")


def _show_summary(trace: dict) -> None:
    facts = {
        "Status": "OK" if trace["status"] == "ok" else "Failed",
        "Took": duration_text(trace["duration_ms"]),
        "AI calls": trace["llm_calls"],
        "Tokens (in / out)": (
            f"{trace['input_tokens']:,} / {trace['output_tokens']:,}"
        ),
        "Database queries": trace["queries"],
    }
    columns = st.columns(len(facts))
    for column, (name, value) in zip(columns, facts.items(), strict=True):
        column.metric(name, value)
