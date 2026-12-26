import streamlit as st

from ui.design import nothing_yet
from ui.session import client
from ui.traces import pick_log_line, show_trace
from ui.views.paging import Pages

LEVELS = ["INFO", "WARNING", "ERROR"]
SERVICES = {
    None: "API and workers",
    "datalyst-api": "datalyst-api",
    "datalyst-worker": "datalyst-worker",
}
PAGE = 200


def render_logs() -> None:
    st.caption(
        "Warnings and errors from the API and workers, and every line written "
        "while a trace was recorded. Kept as long as traces (Advanced → Activity records)."
    )
    level, service, search = _choose_filters()
    if st.button("Refresh", key="logs-refresh"):
        st.rerun()
    pages = Pages("logs", (level, service, search), PAGE)
    lines = pages.load(
        lambda **part: client().activity.logs(
            level=level, service=service, search=search or None, **part
        )
    )
    if not lines and pages.is_first:
        nothing_yet("No log lines match.")
        return
    line = pick_log_line(lines, f"logs:{pages.key}")
    pages.buttons()
    if line is None:
        st.caption("Select a line to see the whole message and its trace.")
        return
    st.code(line["message"], language="text", wrap_lines=True)
    trace_id = line.get("trace_id")
    if trace_id:
        show_trace(trace_id, f"log-trace-{trace_id}")


def _choose_filters() -> tuple[str, str | None, str]:
    """The least level, the service (None for all of them) and the words to find."""
    level_column, service_column, search_column = st.columns([2, 2, 4])
    level = level_column.selectbox("At least", LEVELS, index=LEVELS.index("WARNING"))
    service = service_column.selectbox("From", list(SERVICES), format_func=SERVICES.get)
    search = search_column.text_input("Search the messages", key="log-search")
    return level, service, search.strip()
