from datetime import date
from typing import Any

from ui.charts import ChartSpec, choose_chart
from ui.result_data import NOT_FINITE, more_rows, unique_names
from ui.speech.periods import are_months, is_last_running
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
    running = ""
    if chart.kind == "line":
        points, running = _along_time(points, has_more)
    else:
        points = [(say_value(label), value) for label, value in points]
    name = say_name(chart.y[0])
    (at_highest, highest) = max(points, key=lambda point: point[1])
    (at_lowest, lowest) = min(points, key=lambda point: point[1])
    if highest == lowest:
        return f"{name} is {say_value(highest)} for all {len(points):,} results"
    ends = (
        f"The highest is {at_highest}, with {say_value(highest)}, "
        f"and the lowest is {at_lowest}, with {say_value(lowest)}"
    )
    if has_more:
        # Only part of the rows arrived: no claims about the whole.
        return f"{name}, in the first {len(points):,} results. {ends}"
    if chart.kind == "bar":
        return f"{name} by {say_name(chart.x).lower()}. {ends}"
    return f"{name} {_say_change(points)}. {running}{ends}"


def _along_time(points: list[Point], has_more: bool) -> tuple[list[Point], str]:
    """The points in order, with their times in words. A last one that isn't over yet
    is left out, and named: so far, its amount is small."""
    points = sorted(points, key=lambda point: str(point[0]))
    times = [str(time) for time, _ in points]
    is_running = not has_more and is_last_running(times, date.today())
    if are_months(times):
        times = [time[: len("2025-03")] for time in times]
    said = [(say_time(time), point[1]) for time, point in zip(times, points)]
    if is_running:
        now, _ = said.pop()
        return said, f"{now} isn't over yet. "
    return said, ""


def _say_change(points: list[Point]) -> str:
    (start, first), (end, last) = points[0], points[-1]
    span = f"between {start} and {end}"
    change = last - first
    if abs(change) <= abs(first) * STEADY:
        return f"ended about where it started, at {say_value(last)} {span}"
    went = "went up" if change > 0 else "went down"
    return f"{went} from {say_value(first)} to {say_value(last)} {span}"
