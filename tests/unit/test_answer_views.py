"""Which answers are a sentence, a table or a chart, and asking for another view."""

import pytest

from tests.unit.test_ui import FakeClient, _page
from ui.charts import choose_views, draw_chart
from ui.charts.wishes import wished_view
from ui.results import show_result
from ui.results.frame import result_frame
from ui.speech import spoken_answer

TOTALS = "SELECT region, sum(amount) AS sales FROM orders GROUP BY region"
REGIONS = {
    "columns": ["region", "sales"],
    "rows": [["EU", 50], ["US", 30], ["IN", 20]],
    "row_count": 3,
}
MONTHS = {
    "columns": ["month", "sales"],
    "rows": [["2026-03", 5], ["2026-01", 7], ["2026-02", 9]],
    "row_count": 3,
}


def _result(columns, *rows, **more):
    return {"columns": columns, "rows": list(rows), "row_count": len(rows), **more}


def _shown(result, question="", query=""):
    page = _page(FakeClient(), lambda: show_result(result, "k", question, query))
    test = page.run()
    assert not test.exception, test.exception
    return test


@pytest.mark.parametrize(
    ("question", "view"),
    [
        ("Sales by region as a pie chart", "pie"),
        ("show it as a pie", "pie"),
        ("Give me a bar graph of sales", "bar"),
        ("sales per month as bars", "bar"),
        ("a line chart of orders", "line"),
        ("Plot sales by month", "chart"),
        ("sales by month in a chart", "chart"),
        ("can you draw me a graph of sales", "chart"),
        ("sales by region, no chart", "table"),
        ("don’t show a pie chart", "table"),
        ("without any graph please", "table"),
        ("sales by region as a table", "table"),
        ("How many orders per region?", None),
        ("orders with more than one line", None),
        ("use the table orders", None),
        ("which bars and pie shops sold most", None),
        ("list all plots of land in Pune", None),
        ("take the total from the column amount", None),
    ],
)
def test_what_a_question_asks_for(question, view):
    assert wished_view(question) == view


@pytest.mark.parametrize(
    ("result", "query", "first"),
    [
        (REGIONS, TOTALS, "bar"),
        (REGIONS, '[{"$group": {"_id": "$region"}}]', "bar"),
        (REGIONS, "SELECT name, price FROM products", "table"),
        (_result(["region", "sales"], ["EU", 5], ["US", 3]), TOTALS, "table"),
        (MONTHS, "SELECT month, sales FROM monthly", "line"),
        (_result(["name", "phone"], *[[c, 9812345670] for c in "abc"]), TOTALS, None),
        (_result(["c", "phone_number"], *[[c, 98123] for c in "abc"]), TOTALS, None),
        (_result(["c", "phone_orders"], *[[c, 98] for c in "abc"]), TOTALS, "bar"),
    ],
)
def test_charts_are_for_trends_and_totals(result, query, first):
    views = choose_views(result, query=query)
    assert views.first == (first or "table")
    assert bool(views.charts) == (first is not None)


def test_the_wish_decides_when_the_rows_allow_it():
    assert choose_views(REGIONS, "as a pie chart", TOTALS).first == "pie"
    assert choose_views(REGIONS, "no chart", TOTALS).first == "table"
    assert choose_views(REGIONS, "plot the prices").first == "bar"
    assert choose_views(MONTHS, "as a bar chart").first == "bar"
    views = choose_views(REGIONS, "as a line chart", TOTALS)
    assert (views.first, views.refused) == ("bar", "line")


@pytest.mark.parametrize(
    "result",
    [
        _result(["shop", "profit"], ["A", 5], ["B", -3], ["C", 1]),
        _result(["shop", "profit"], ["A", 0], ["B", 0]),
        _result(["shop", "profit"], ["A", 5], ["B", None]),
        _result(["shop", "profit"], *[[f"s{n}", n] for n in range(9)]),
        _result(["shop", "a", "b"], ["A", 5, 1], ["B", 3, 2]),
        {**REGIONS, "more_rows": True},
    ],
)
def test_a_pie_is_only_offered_for_parts_of_a_whole(result):
    assert "pie" not in choose_views(result, query=TOTALS).charts


def test_slices_with_the_same_beginning_stay_apart():
    names = ["A very long name of a shop in " + city for city in ("Pune", "Oslo")]
    result = _result(["shop", "sales"], [names[0], 3], [names[1], 1])
    figure = draw_chart(result_frame(result), choose_views(result).charts["pie"])
    assert len(set(figure.data[0].labels)) == 2
    assert len(set(figure.data[0].marker.colors)) == 2


def test_bars_over_time_are_in_order():
    figure = draw_chart(result_frame(MONTHS), choose_views(MONTHS).charts["bar"])
    assert list(figure.data[0].x) == ["2026-01", "2026-02", "2026-03"]


@pytest.mark.parametrize(
    ("result", "said"),
    [
        (_result(["customer"], ["Ann"]), "Customer: **Ann**"),
        (
            _result(["name", "total_spent"], ["Ann", 1500.5]),
            "Name: **Ann**, Total spent: **1,500\\.5**",
        ),
        (_result(["is_active"], [True]), "Is active: **yes**"),
        (
            _result(["last_order"], ["2026-03-05T00:00:00"]),
            "Last order: **5 March 2026**",
        ),
        (
            _result(["order_id", "sku"], [10432, "A*1"]),
            "Order id: **10432**, Sku: **A\\*1**",
        ),
        (_result(["share"], [None]), "Share: **nothing**"),
    ],
)
def test_one_row_is_a_sentence(result, said):
    test = _shown(result)
    assert [m.value for m in test.markdown] == [said]
    assert not test.dataframe


def test_a_record_with_many_columns_has_a_line_for_each():
    test = _shown(_result(list("abcdef"), [1, 2, 3, 4, 5, "x\ny"]))
    assert len(test.markdown[0].value.splitlines()) == 7
    assert not test.dataframe


@pytest.mark.parametrize(
    ("name", "value", "shown"),
    [
        ("total", 1234.5, "1,234.5"),
        ("rate", 0.00421, "0.0042"),
        ("year", 2025, "2025"),
        ("order_id", 10432, "10432"),
    ],
)
def test_one_number(name, value, shown):
    assert _shown(_result([name], [value])).metric[0].value == shown


def test_nothing_found_is_said():
    test = _shown(_result(["name"]))
    assert "Nothing matched your question." in [m.value for m in test.markdown]
    assert not test.dataframe


def test_another_view_can_be_picked():
    test = _shown(REGIONS, query=TOTALS)
    assert not test.dataframe and len(test.get("plotly_chart")) == 1
    test.button_group[0].set_value("table").run()
    assert not test.exception, test.exception
    assert len(test.dataframe) == 1 and not test.get("plotly_chart")


def test_a_chart_that_can_not_be_drawn_is_explained():
    names = _result(["name", "city"], ["Ann", "Pune"], ["Bo", "Oslo"])
    test = _shown(names, "customers as a pie chart")
    assert test.caption[0].value == "These rows can't be shown as a pie chart."
    assert len(test.dataframe) == 1


def test_what_is_read_aloud_names_what_is_on_screen():
    rows = [["EU", 50], ["US", 30], ["IN", 20], ["UK", 10]]
    answer = {"result": _result(["region", "sales"], *rows), "query": TOTALS}
    assert spoken_answer(answer).endswith("The chart is on the screen.")
    answer["question"] = "Sales by region as a table"
    assert spoken_answer(answer).endswith("The table is on the screen.")
