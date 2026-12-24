from typing import Any

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from ui.charts import choose_chart, draw_chart
from ui.charts.labels import as_words
from ui.design import count, plain
from ui.result_data import drawable, laid_out, more_rows
from ui.results.frame import result_frame
from ui.results.times import readable_times
from ui.speech import chart_sentence


def show_result(result: dict | None, key: str) -> None:
    """One number, a chart with its table, or only the table."""
    if not result:
        return
    result = laid_out(result)
    frame = result_frame(result)
    chart = choose_chart(list(frame.columns), drawable(result["rows"]))
    if chart.kind == "metric":
        st.metric(plain(as_words(chart.y[0])), _format(frame.iloc[0, 0]))
    elif (figure := draw_chart(frame, chart)) is not None:
        _show_chart_and_table(figure, frame, result, key)
    else:
        _show_table(frame, result, key)


def _format(value: Any) -> str:
    if isinstance(value, float):
        return f"{value:,.2f}"
    if isinstance(value, int):
        return f"{value:,}"
    return str(value)


def _show_chart_and_table(
    figure: go.Figure, frame: pd.DataFrame, result: dict, key: str
) -> None:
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
            st.caption(rows_note(result))
    with table_tab:
        _show_table(frame, result, key)


def _show_table(frame: pd.DataFrame, result: dict, key: str) -> None:
    st.dataframe(
        readable_times(frame), width="stretch", hide_index=True, key=f"table-{key}"
    )
    st.caption(rows_note(result))


def rows_note(result: dict) -> str:
    note = count(result["row_count"], "row")
    if more_rows(result):
        return f"Only the first {note}; there are more. Ask for a total or a filter."
    if result.get("truncated"):
        return f"{note}. Long values are cut."
    return note
