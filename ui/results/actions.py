import streamlit as st

from ui.design import count
from ui.results.feedback import feedback_buttons
from ui.results.frame import csv_file
from ui.results.listening import listen_button
from ui.results.menus import menu_key
from ui.results.promote import promote_button
from ui.results.trace import trace_button
from ui.session import is_admin
from ui.traces import show_query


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
            feedback_buttons(entry_id, key, given)
        if any(
            answer.get(part) for part in ("result", "text", "error", "memory_notes")
        ):
            listen_button(answer, key)
        if result:
            _download_button(result, key)
        if answer.get("query") or answer.get("trace_id"):
            with st.popover(
                "Query and details",
                icon=":material/more_horiz:",
                type="tertiary",
                help="Query and details",
                key=menu_key(f"more-{key}"),
            ):
                _details(answer, key, can_promote and rated)


def _download_button(result: dict, key: str) -> None:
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
    if facts := _facts(answer):
        st.caption(" · ".join(facts))
    if answer.get("trace_id"):
        trace_button(answer["trace_id"], key)
    if is_admin() and can_promote:
        promote_button(answer["id"], key)


def _facts(answer: dict) -> list[str]:
    """How much work the answer was, and where it was looked for."""
    facts = []
    if "attempts" in answer:
        facts.append(count(answer["attempts"], "attempt"))
    if "duration_ms" in answer:
        facts.append(f"{answer['duration_ms'] / 1000:.1f} s")
    if answer.get("tables"):
        facts.append("Tables looked at: " + ", ".join(answer["tables"]))
    return facts
