import pandas as pd
import plotly.express as px
import plotly.graph_objects as go

from ui.charts.choice import ChartSpec
from ui.charts.labels import short_name, without_tags


def draw_pie(frame: pd.DataFrame, spec: ChartSpec) -> go.Figure:
    names = _slice_names(frame[spec.x])
    # Without ``color``, the slices would not get the colors of the app.
    figure = px.pie(names=names, values=frame[spec.y[0]], color=names)
    figure.update_traces(
        textinfo="percent",
        hovertemplate="%{label}: %{value:,} (%{percent})<extra></extra>",
        sort=False,
        direction="clockwise",
    )
    figure.update_layout(
        margin={"l": 8, "r": 8, "t": 16, "b": 8},
        height=340,
        legend={"title": None},
    )
    return figure


def _slice_names(values: pd.Series) -> list[str]:
    names = [
        "(empty)" if pd.isna(value) else str(value).removesuffix("T00:00:00")
        for value in values
    ]
    short = [short_name(name) for name in names]
    # Plotly would make one slice of two with the same name.
    return short if len(set(short)) == len(short) else [without_tags(n) for n in names]
