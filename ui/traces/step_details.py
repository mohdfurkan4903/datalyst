import streamlit as st

from ui.design import count, written
from ui.traces.ai_call import show_ai_call
from ui.traces.query import show_query
from ui.traces.spans import (
    attributes_of,
    duration_text,
    is_ai_call,
    is_database_query,
)
from ui.traces.steps import Step

SHOWN_ATTRIBUTES = {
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


def show_step(step: Step) -> None:
    span = step.span
    attributes = attributes_of(span)
    with st.expander(_title(step)):
        if span.get("status_message"):
            st.error(written(span["status_message"]))
        if is_ai_call(span):
            show_ai_call(attributes)
        elif is_database_query(span):
            _show_database_query(attributes)
        else:
            _show_own_attributes(attributes)
        _show_exceptions(span)
        with st.popover("All attributes"):
            st.json(attributes, expanded=True)


def _title(step: Step) -> str:
    indent = "· " * step.depth
    failed = " (failed)" if step.span["status"] == "error" else ""
    duration = duration_text(step.span["duration_ms"])
    return f"{indent}{step.label}{failed} · {duration}"


def _show_database_query(attributes: dict) -> None:
    show_query(attributes["db.query.text"])
    row_count = attributes.get("db.response.returned_rows")
    if row_count is not None:
        st.caption(count(row_count, "row"))


def _show_own_attributes(attributes: dict) -> None:
    for name, label in SHOWN_ATTRIBUTES.items():
        value = attributes.get(name)
        if value in (None, "", []):
            continue
        if isinstance(value, list):
            value = ", ".join(str(part) for part in value)
        st.markdown(f"**{label}:** {value}")
    if query := attributes.get("datalyst.sql"):
        show_query(query)


def _show_exceptions(span: dict) -> None:
    for event in span.get("events", []):
        if event.get("name") != "exception":
            continue
        exception = event.get("attributes", {})
        st.markdown(f"**Exception:** `{exception.get('exception.type', 'error')}`")
        if exception.get("exception.message"):
            st.caption(written(exception["exception.message"]))
        if exception.get("exception.stacktrace"):
            st.code(exception["exception.stacktrace"], language="python")
