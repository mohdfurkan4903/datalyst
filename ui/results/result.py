import pandas as pd
import streamlit as st

from ui.charts import Views, choose_chart, choose_views, draw_chart
from ui.charts.labels import as_words
from ui.design import count, plain
from ui.result_data import drawable, laid_out, more_rows
from ui.results.frame import result_frame
from ui.results.one_row import all_said, number_as_text, show_only_row
from ui.results.times import readable_times
from ui.speech import NOTHING_FOUND, chart_sentence

TABLE = "table"
VIEW_NAMES = {"line": "Line", "bar": "Bars", "pie": "Pie", TABLE: "Table"}
VIEW_ICONS = {
    "line": "show_chart",
    "bar": "bar_chart",
    "pie": "pie_chart",
    TABLE: "table",
}


def show_result(
    result: dict | None,
    key: str,
    question: str | None = "",
    query: str | None = "",
    text: str | None = None,
) -> None:
    """A sentence for one row, and a table or a chart for more. The question can say
    which it should be, and the query whether the rows are totals or a list. What the
    answer's ``text`` says already isn't said again."""
    if not result:
        return
    result = laid_out(result)
    if not result["rows"]:
        st.write(NOTHING_FOUND)
    elif len(result["rows"]) == 1:
        _show_only_row(result, text or "")
    else:
        views = choose_views(result, question or "", query or "")
        _show_rows(result, views, key, has_text=bool(text))


def _show_only_row(result: dict, text: str) -> None:
    frame, row = result_frame(result), drawable(result["rows"])[0]
    columns = list(frame.columns)
    is_said = all_said(text, columns, row)
    if not is_said and choose_chart(columns, [row]).kind == "metric":
        name = columns[0]
        st.metric(plain(as_words(name)), number_as_text(name, row[0]))
    elif not is_said:
        show_only_row(columns, row)
    if result.get("truncated") or more_rows(result):
        st.caption(rows_note(result))


def _show_rows(result: dict, views: Views, key: str, has_text: bool) -> None:
    frame = result_frame(result)
    if views.refused:
        wanted = "chart" if views.refused == "chart" else f"{views.refused} chart"
        st.caption(f"These rows can't be shown as a {wanted}.")
    view = _pick_view(views, key) if views.charts else TABLE
    if view == TABLE:
        _show_table(frame, result, key)
        return
    figure = draw_chart(frame, views.charts[view])
    if figure is None:
        _show_table(frame, result, key)
        return
    if not has_text and (said := chart_sentence(result)):
        st.text(said)  # not Markdown: it holds values from the database
    st.plotly_chart(
        figure,
        width="stretch",
        key=f"chart-{view}-{key}",
        config={"displayModeBar": False},
    )
    if result.get("truncated"):
        st.caption(rows_note(result))


def _pick_view(views: Views, key: str) -> str:
    return st.segmented_control(
        "Show as",
        [*views.charts, TABLE],
        default=views.first,
        required=True,
        format_func=lambda view: f":material/{VIEW_ICONS[view]}: {VIEW_NAMES[view]}",
        key=f"view-{key}",
        label_visibility="collapsed",
    )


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
