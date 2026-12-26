"""Chooses between a sentence, a table and a chart: the simplest that tells it all."""

import re
from dataclasses import dataclass, replace
from typing import Any

from ui.charts.choice import MAX_BAR_ROWS, ChartSpec, choose_chart
from ui.charts.columns import column_values
from ui.charts.wishes import ANY_CHART, TABLE, wished_view
from ui.result_data import NOT_FINITE, drawable, laid_out, more_rows, unique_names

# Two values are compared faster by reading them.
FEWEST_POINTS = 3
MOST_SLICES = 8

_GROUPS = re.compile(r"\bGROUP\s+BY\b|\$group\b|\$sortByCount\b", re.IGNORECASE)


@dataclass(frozen=True)
class Views:
    """How an answer can be looked at, and how it is shown at first."""

    first: str  # "table", or the kind of a chart
    charts: dict[str, ChartSpec]
    refused: str | None = None  # the chart that was asked for but can't show this

    @property
    def shows_chart(self) -> bool:
        return self.first in self.charts


def choose_views(result: dict, question: str = "", query: str = "") -> Views:
    result = laid_out(result)
    columns, rows = unique_names(result["columns"]), drawable(result["rows"])
    charts = _possible_charts(columns, rows, more_rows(result))
    wish = wished_view(question)
    if wish == TABLE:
        return Views(TABLE, charts)
    if wish in charts:
        return Views(wish, charts)
    if wish == ANY_CHART and charts:
        return Views(next(iter(charts)), charts)
    first = TABLE
    if charts and len(rows) >= FEWEST_POINTS and _tells_more(charts, query):
        first = next(iter(charts))
    return Views(first, charts, refused=wish)


def _possible_charts(
    columns: list[str], rows: list[list[Any]], has_more: bool
) -> dict[str, ChartSpec]:
    """By kind, the most fitting first."""
    best = choose_chart(columns, rows)
    if best.kind not in ("line", "bar"):
        return {}
    charts = {best.kind: best}
    if best.kind == "line" and _has_room_for_bars(rows):
        charts["bar"] = replace(best, kind="bar")
    if not has_more and _are_shares(best, columns, rows):
        charts["pie"] = replace(best, kind="pie")
    return charts


def _tells_more(charts: dict[str, ChartSpec], query: str) -> bool:
    """A trend and totals per group do. A list, such as products with their prices, is
    looked things up in."""
    return "line" in charts or bool(_GROUPS.search(query))


def _has_room_for_bars(rows: list[list[Any]]) -> bool:
    return len(rows) <= MAX_BAR_ROWS


def _are_shares(spec: ChartSpec, columns: list[str], rows: list[list[Any]]) -> bool:
    """Whether the amounts can be the slices of one whole."""
    if len(spec.y) != 1 or spec.color or len(rows) > MOST_SLICES:
        return False
    amounts = column_values(columns, rows, spec.y[0])
    if any(amount is None or amount in NOT_FINITE for amount in amounts):
        return False
    return min(amounts) >= 0 and sum(amounts) > 0
