import logging

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import plotly.io

from ui.charts.axis import place_on_axis
from ui.charts.choice import ChartSpec
from ui.charts.labels import as_words, short_name
from ui.charts.panels import give_own_scales, need_own_scales
from ui.charts.pie import draw_pie
from ui.result_data import NOT_FINITE

logger = logging.getLogger(__name__)

# How many chart colors .streamlit/config.toml has. The next series get the same ones
# again, with another line or filling.
COLORS = 8
DASHES = ("solid", "dash", "dot")
FILLINGS = ("", "/", "x", ".", "-", "+", "|")

# Plotly would pick orjson when it is installed. Charts always use Python's own writer.
plotly.io.json.config.default_engine = "json"


def draw_chart(frame: pd.DataFrame, spec: ChartSpec) -> go.Figure | None:
    if spec.kind not in ("line", "bar", "pie") or len(frame) < 2:
        return None
    try:
        if spec.kind == "pie":
            return draw_pie(frame, spec)
        frame, axis = place_on_axis(frame, spec)
        frame = _with_numbers(frame, spec.y)
        figure = _plot(frame, spec)
    except Exception:
        # The table still answers the question. An error here would take the rest
        # of the chat, and its question box, down with it.
        logger.warning("Could not draw a chart of an answer", exc_info=True)
        return None
    _style_marks(figure, spec)
    _tell_series_apart(figure, spec)
    _name_series(figure, spec)
    _say_on_hover(figure, spec)
    _style_layout(figure, spec, axis)
    if need_own_scales(frame, spec.y):
        give_own_scales(figure, spec.y)
    return figure


def _with_numbers(frame: pd.DataFrame, measures: list[str]) -> pd.DataFrame:
    for name in measures:  # there is no place for "NaN" or "Infinity"
        frame[name] = frame[name].where(~frame[name].isin(NOT_FINITE), None)
        frame[name] = pd.to_numeric(frame[name])
    return frame


def _plot(frame: pd.DataFrame, spec: ChartSpec) -> go.Figure:
    draw = px.line if spec.kind == "line" else px.bar
    y = spec.y if _has_several_measures(spec) else spec.y[0]
    return draw(frame, x=spec.x, y=y, color=spec.color)


def _has_several_measures(spec: ChartSpec) -> bool:
    return len(spec.y) > 1


def _style_marks(figure: go.Figure, spec: ChartSpec) -> None:
    if spec.kind == "line":
        figure.update_traces(
            mode="lines+markers", line={"width": 2}, marker={"size": 8}
        )
        return
    figure.update_traces(marker={"cornerradius": 4})
    # Two measures side by side: on top of each other they'd look added up.
    figure.update_layout(barmode="group" if _has_several_measures(spec) else "relative")


def _tell_series_apart(figure: go.Figure, spec: ChartSpec) -> None:
    for number, series in enumerate(figure.data[COLORS:], start=COLORS):
        times_used, place = divmod(number, COLORS)
        same_color = figure.data[place]
        if spec.kind == "line":
            dash = DASHES[times_used % len(DASHES)]
            series.line.update(color=same_color.line.color, dash=dash)
        else:
            filling = FILLINGS[times_used % len(FILLINGS)]
            series.marker.color = same_color.marker.color
            series.marker.pattern.shape = filling


def _name_series(figure: go.Figure, spec: ChartSpec) -> None:
    named = as_words if _has_several_measures(spec) else short_name
    figure.for_each_trace(lambda trace: trace.update(name=named(trace.name)))


def _say_on_hover(figure: go.Figure, spec: ChartSpec) -> None:
    """Such as "Revenue: 1,200". Over a line, the point in time is said once, above."""
    where = "" if spec.kind == "line" else "%{x}<br>"
    for series in figure.data:
        name = series.name or as_words(spec.y[0])
        series.hovertemplate = f"{where}{name}: %{{y:,}}<extra></extra>"


def _style_layout(figure: go.Figure, spec: ChartSpec, axis: dict) -> None:
    figure.update_layout(
        margin={"l": 8, "r": 8, "t": 16, "b": 8},
        height=340,
        bargap=0.35,
        hovermode="x unified" if spec.kind == "line" else "closest",
        legend={"orientation": "h", "y": 1.02, "yanchor": "bottom", "title": None},
    )
    figure.update_xaxes(title=as_words(spec.x or ""), showgrid=False, **axis)
    figure.update_yaxes(
        title=None if _has_several_measures(spec) else as_words(spec.y[0])
    )
