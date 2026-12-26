from dataclasses import dataclass, field
from typing import Any

from ui.charts.columns import (
    column_values,
    is_identifier,
    is_part_of_time,
    looks_temporal,
    numeric_columns,
)

MAX_BAR_ROWS = 50
MAX_LINE_ROWS = 5000
MAX_LINES = 20
MAX_MEASURES = 3


@dataclass(frozen=True)
class ChartSpec:
    kind: str
    x: str | None = None
    y: list[str] = field(default_factory=list)
    color: str | None = None


def choose_chart(columns: list[str], rows: list[list[Any]]) -> ChartSpec:
    if not rows or not columns:
        return ChartSpec("none")
    numbers = numeric_columns(columns, rows)
    if len(rows) == 1 and len(columns) == 1 and numbers:
        return ChartSpec("metric", y=numbers)
    if len(rows) < 2:
        return ChartSpec("none")
    spec = _line_or_bar(columns, rows, numbers)
    if spec is None or not _can_be_read(spec, columns, rows):
        return ChartSpec("none")
    return spec


def _line_or_bar(
    columns: list[str], rows: list[list[Any]], numbers: list[str]
) -> ChartSpec | None:
    """A line over time, or else a bar for each label."""
    times = [c for c in columns if looks_temporal(c, column_values(columns, rows, c))]
    parts = [c for c in numbers if is_part_of_time(c, column_values(columns, rows, c))]
    named = [*times, *parts]
    labels = [c for c in columns if c not in numbers or c in named]
    measures = [c for c in numbers if c not in named and not is_identifier(c)]
    measures = measures[:MAX_MEASURES]
    if not measures or not labels:
        return None
    # The months of two years lie beside each other, each year in its own color.
    x = (parts or times or labels)[0]
    other_labels = [c for c in labels if c != x]
    return ChartSpec(
        kind="line" if x in times else "bar",
        x=x,
        y=measures,
        color=other_labels[0] if other_labels and len(measures) == 1 else None,
    )


def _can_be_read(spec: ChartSpec, columns: list[str], rows: list[list[Any]]) -> bool:
    if spec.kind == "line" and _is_list_of_records(spec, columns, rows):
        return False
    most_rows = MAX_LINE_ROWS if spec.kind == "line" else MAX_BAR_ROWS
    return len(rows) <= most_rows and _has_own_places(spec, columns, rows)


def _is_list_of_records(
    spec: ChartSpec, columns: list[str], rows: list[list[Any]]
) -> bool:
    """Lines between orders or customers would mean nothing."""
    if any(column.lower() == "id" for column in columns):
        return True
    if not spec.color:
        return False
    points = column_values(columns, rows, spec.color)
    lines = len(set(map(str, points)))
    return lines > MAX_LINES or lines == len(points)


def _has_own_places(spec: ChartSpec, columns: list[str], rows: list[list[Any]]) -> bool:
    """Two customers called Ann would be drawn as one, with the sum of both."""
    labels = [column_values(columns, rows, c) for c in (spec.x, spec.color) if c]
    places = {tuple(map(str, place)) for place in zip(*labels, strict=True)}
    return len(places) == len(rows)
