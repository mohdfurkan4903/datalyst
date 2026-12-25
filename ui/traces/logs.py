import pandas as pd
import streamlit as st

from ui.design import local_time
from ui.traces.row_picker import pick_row

COLUMNS = {
    "When": st.column_config.DatetimeColumn(format="YYYY-MM-DD HH:mm:ss.SSS"),
    "Message": st.column_config.TextColumn(width="large"),
}


def show_logs(lines: list[dict], key: str) -> None:
    st.dataframe(
        pd.DataFrame([_row(line) for line in lines]),
        width="stretch",
        hide_index=True,
        key=key,
        column_config=COLUMNS,
    )


def pick_log_line(lines: list[dict], key: str) -> dict | None:
    """The same table, which also says to which trace each line belongs. Returns the
    line picked by the user."""
    rows = [{**_row(line), "Trace": line.get("trace_id") or ""} for line in lines]
    return pick_row(pd.DataFrame(rows), lines, key, column_config=COLUMNS)


def _row(line: dict) -> dict:
    return {
        "When": local_time(line["created_at"]),
        "Level": line["level"].capitalize(),
        "Message": line["message"],
        "Logger": line["logger"],
        "Service": line["service"],
    }
