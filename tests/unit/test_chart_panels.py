"""Amounts of very different sizes in one chart: revenue and number of orders."""

import pytest

from ui.charts import choose_chart, draw_chart
from ui.charts.panels import need_own_scales
from ui.results.frame import result_frame


def _chart(columns, rows):
    result = {"columns": columns, "rows": rows, "row_count": len(rows)}
    return draw_chart(result_frame(result), choose_chart(columns, rows))


COUNTRIES = [["DE", 120, 90000.5], ["FR", 80, 70100.0], ["IT", 60, 50000.0]]
MONTHS = [["2025-01", 120, 90000.5], ["2025-02", 80, 70100.0], ["2025-03", 60, 5000.0]]


@pytest.mark.parametrize("rows", [COUNTRIES, MONTHS], ids=["bars", "lines"])
def test_a_small_amount_gets_its_own_scale(rows):
    x = "month" if rows is MONTHS else "country"
    figure = _chart([x, "orders", "revenue"], rows)

    orders, revenue = figure.data
    assert {orders.yaxis or "y", revenue.yaxis or "y"} == {"y", "y2"}
    upper, lower = figure.layout.yaxis.domain, figure.layout.yaxis2.domain
    assert upper[0] > lower[1]
    assert figure.layout.yaxis.title.text == "Orders"
    assert figure.layout.yaxis2.title.text == "Revenue"
    assert figure.layout.xaxis.anchor == "y2"
    assert not figure.layout.showlegend
    assert orders.marker.color != revenue.marker.color or orders.line.color


def test_bars_of_own_scales_are_as_wide_as_a_single_one():
    figure = _chart(["country", "orders", "revenue"], COUNTRIES)
    assert all(bars.offsetgroup is None for bars in figure.data)


def test_amounts_of_similar_size_share_a_scale():
    rows = [["DE", 120, 100], ["FR", 80, 70], ["IT", 60, 50]]
    figure = _chart(["country", "orders", "customers"], rows)
    assert len({bars.yaxis for bars in figure.data}) == 1


@pytest.mark.parametrize("empty", [0, None])
def test_an_amount_that_is_nothing_everywhere_shares_the_scale(empty):
    rows = [["DE", 120, empty], ["FR", 80, 0], ["IT", 60, empty]]
    figure = _chart(["country", "orders", "returns"], rows)
    assert len({bars.yaxis for bars in figure.data}) == 1


def test_losses_count_by_their_size():
    rows = [["DE", 1, -90000], ["FR", 2, -80000], ["IT", 3, -70000]]
    figure = _chart(["country", "orders", "result"], rows)
    assert len({bars.yaxis for bars in figure.data}) == 2


def test_three_amounts_get_three_places():
    rows = [["DE", 1, 500, 90000], ["FR", 2, 400, 80000], ["IT", 3, 300, 70000]]
    figure = _chart(["country", "returns", "orders", "revenue"], rows)
    assert len({bars.yaxis for bars in figure.data}) == 3
    assert figure.layout.xaxis.anchor == "y3"


def test_a_chart_says_values_in_plain_words():
    bars = _chart(["country", "total_revenue"], [row[::2] for row in COUNTRIES])
    lines = _chart(["month", "orders", "revenue"], MONTHS)

    assert bars.data[0].hovertemplate == "%{x}<br>Total revenue: %{y:,}<extra></extra>"
    assert [line.hovertemplate for line in lines.data] == [
        "Orders: %{y:,}<extra></extra>",
        "Revenue: %{y:,}<extra></extra>",
    ]


def test_a_chart_names_the_series_with_the_value():
    rows = [["2025-01", "<b>EU", 5], ["2025-02", "<b>EU", 7], ["2025-01", "US", 3]]
    rows.append(["2025-02", "US", 4])
    first = _chart(["month", "region", "orders"], rows).data[0]
    assert first.hovertemplate == "&lt;b&gt;EU: %{y:,}<extra></extra>"


def test_a_whole_number_that_is_mostly_missing_can_be_compared():
    rows = [["DE", 120, None], ["FR", 80, None], ["IT", 60, 90000]]
    figure = _chart(["country", "orders", "revenue"], rows)
    assert len({bars.yaxis for bars in figure.data}) == 2


def test_an_amount_without_any_number_is_drawn():
    frame = result_frame(
        {"columns": ["month", "a", "b"], "rows": [["2025-01", 1, 0], ["2025-02", 2, 0]]}
    )
    frame["b"] = frame["b"].astype("Int64").where(frame["b"] > 0)
    assert not need_own_scales(frame, ["a", "b"])
