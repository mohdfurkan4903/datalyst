from typing import Any

from ui.charts import ChartSpec, choose_chart
from ui.result_data import NOT_FINITE, more_rows, unique_names
from ui.speech.words import say_name, say_time, say_value, shorten

# So few rows are best read out.
FEW_POINTS = 3
# A difference smaller than this share of the first value is "about the same".
STEADY = 0.02

Point = tuple[Any, Any]


def chart_sentence(result: dict) -> str | None:
    """What a chart shows, in words, or None when a sentence can't tell it."""
    columns, rows = unique_names(result["columns"]), result["rows"]
    chart = choose_chart(columns, rows)
    return describe_chart(chart, columns, rows, more_rows(result))


def describe_chart(
    chart: ChartSpec, columns: list[str], rows: list[list[Any]], has_more: bool
) -> str | None:
    """One measure over time or by category, in words. None when there is no such
    chart, or it shows more than a sentence can tell."""
    if chart.kind not in ("line", "bar") or len(chart.y) != 1 or chart.color:
        return None
    points = _points(chart, columns, rows)
    places = {str(label) for label, _ in points}
    if len(points) <= FEW_POINTS or len(places) < len(points):
        return None
    return shorten(_describe(chart, points, has_more)) + "."


def _points(chart: ChartSpec, columns: list[str], rows: list[list[Any]]) -> list[Point]:
    label, measure = columns.index(chart.x), columns.index(chart.y[0])
    left_out = (None, *NOT_FINITE)
    return [(row[label], row[measure]) for row in rows if row[measure] not in left_out]


def _describe(chart: ChartSpec, points: list[Point], has_more: bool) -> str:
    name = say_name(chart.y[0])
    highest = max(points, key=lambda point: point[1])
    lowest = min(points, key=lambda point: point[1])
    if highest[1] == lowest[1]:
        return f"{name} is {say_value(highest[1])} for all {len(points):,} results"
    ends = (
        f"The highest is {_say_point(chart, highest)}, "
        f"and the lowest is {_say_point(chart, lowest)}"
    )
    if has_more:
        # Only part of the rows arrived: no claims about the whole.
        return f"{name}, in the first {len(points):,} results. {ends}"
    if chart.kind == "bar":
        return f"{name} by {say_name(chart.x).lower()}. {ends}"
    return f"{name} {_say_change(points)}. {ends}"


def _say_change(points: list[Point]) -> str:
    in_time_order = sorted(points, key=lambda point: str(point[0]))
    (start, first), (end, last) = in_time_order[0], in_time_order[-1]
    span = f"between {say_time(start)} and {say_time(end)}"
    change = last - first
    if abs(change) <= abs(first) * STEADY:
        return f"ended about where it started, at {say_value(last)} {span}"
    went = "went up" if change > 0 else "went down"
    return f"{went} from {say_value(first)} to {say_value(last)} {span}"


def _say_point(chart: ChartSpec, point: Point) -> str:
    label, value = point
    place = say_time(label) if chart.kind == "line" else say_value(label)
    return f"{place}, with {say_value(value)}"
