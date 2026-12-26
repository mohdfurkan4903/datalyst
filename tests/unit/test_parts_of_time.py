"""Months, quarters and hours that are only a number."""

import pytest

from datalyst.catalog.query_tables import referenced_tables
from ui.charts import choose_chart, draw_chart
from ui.results.frame import result_frame

MONTHS = [[month, month * 10.5] for month in range(1, 13)]


@pytest.mark.parametrize("name", ["month", "Month", "month_number", "_id.month"])
def test_months_as_numbers_are_drawn(name):
    chart = choose_chart([name, "revenue"], MONTHS)
    assert (chart.kind, chart.x, chart.y) == ("bar", name, ["revenue"])


@pytest.mark.parametrize("name", ["orders_per_month", "months", "stock"])
def test_an_amount_is_not_a_month(name):
    assert choose_chart([name, "revenue"], MONTHS).kind == "none"


def test_numbers_that_cannot_be_months_are_amounts():
    rows = [["A", 40, 1.5], ["B", 3, 2.5]]
    assert choose_chart(["shop", "month", "revenue"], rows).y == ["month", "revenue"]


def test_months_of_two_years_are_told_apart():
    columns = ["year", "month", "revenue"]
    rows = [[year, *month] for year in (2024, 2025) for month in MONTHS]
    chart = choose_chart(columns, rows)
    assert (chart.kind, chart.x, chart.color) == ("bar", "month", "year")
    frame = result_frame({"columns": columns, "rows": rows, "row_count": len(rows)})
    figure = draw_chart(frame, chart)
    assert [series.name for series in figure.data] == ["2024", "2025"]
    assert list(figure.data[0].x) == [str(n) for n in range(1, 13)]


@pytest.mark.parametrize("dialect", ["oracle", "mysql"])
def test_dual_is_no_table(dialect):
    assert referenced_tables("SELECT 1 FROM dual", dialect) == []
    both = referenced_tables("SELECT 1 FROM DUAL, orders", dialect)
    assert [name.lower() for _, name in both] == ["orders"]
    assert referenced_tables("SELECT 1 FROM shop.dual", dialect)


def test_elsewhere_dual_is_a_table_like_any_other():
    assert referenced_tables("SELECT 1 FROM dual", "postgres") == [(None, "dual")]
