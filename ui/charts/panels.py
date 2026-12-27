"""A place with its own scale for each amount. On one scale, 120 orders beside a
revenue of 90,000 would look like none."""

import pandas as pd
import plotly.graph_objects as go

from ui.charts.labels import as_words

# How many times larger the largest amount may be on one scale.
MOST_APART = 10
PLACE_BETWEEN = 0.1
HEIGHT = 180


def need_own_scales(frame: pd.DataFrame, measures: list[str]) -> bool:
    sizes = [frame[name].abs().max() for name in measures]
    known = [size for size in sizes if pd.notna(size) and size > 0]
    return len(known) > 1 and max(known) > MOST_APART * min(known)


def give_own_scales(figure: go.Figure, measures: list[str]) -> None:
    """The amounts below each other, over the same axis at the bottom."""
    places = len(measures)
    height = (1 - PLACE_BETWEEN * (places - 1)) / places
    for number, (series, name) in enumerate(zip(figure.data, measures, strict=True)):
        axis = str(number + 1) if number else ""
        top = 1 - number * (height + PLACE_BETWEEN)
        series.yaxis = f"y{axis}"
        if series.type == "bar":
            series.update(offsetgroup=None, alignmentgroup=None)
        figure.layout[f"yaxis{axis}"] = {
            "domain": [max(0, top - height), top],
            "title": as_words(name),
            "anchor": "x",
        }
    figure.update_xaxes(anchor=f"y{places}")
    # Each axis already says what it shows.
    figure.update_layout(
        showlegend=False, height=HEIGHT * places + 40, hoversubplots="axis"
    )
