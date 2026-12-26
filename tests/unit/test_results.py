import json
import math
from datetime import timedelta
from decimal import Decimal

import pandas as pd
import pytest

from datalyst.core.models import QueryResult
from ui.charts import choose_chart, draw_chart
from ui.charts.labels import LONGEST_NAME, short_name, without_tags
from ui.result_data import laid_out
from ui.results import reworded
from ui.results.frame import csv_file, result_frame
from ui.speech import chart_sentence, spoken_answer


@pytest.mark.parametrize(
    ("value", "shown"),
    [
        (timedelta(hours=12, minutes=30), "12:30:00"),
        (timedelta(days=3, hours=2), "3 days 2:00:00"),
        (timedelta(days=1), "1 day 0:00:00"),
        (timedelta(hours=-5), "-5:00:00"),
        (timedelta(seconds=1.5), "0:00:01.500000"),
    ],
)
def test_durations_are_shown_as_people_write_them(value, shown):
    result = QueryResult(columns=["d"], rows=[[value]], row_count=1)
    assert json.loads(result.model_dump_json())["rows"] == [[shown]]


NESTED = {
    "columns": ["name", "address", "tags", "phones", "odd"],
    "rows": [
        [
            "Ana",
            {"city": "Madrid", "geo": {"lat": 1.5}},
            ["new", "eu"],
            [{"kind": "home", "no": 1}, {"kind": "work", "no": None}],
            {"a": [[1]]},
        ],
        ["Zed", None, [], None, 5],
    ],
    "row_count": 2,
}


def test_nested_values_are_laid_out_for_people():
    result = laid_out(NESTED)
    assert result["columns"] == [
        "name", "address.city", "address.geo.lat", "tags", "phones", "odd",
    ]  # fmt: skip
    assert result["rows"][0] == [
        "Ana", "Madrid", 1.5, "new, eu", "kind: home, no: 1; kind: work, no: none",
        {"a": [[1]]},
    ]  # fmt: skip
    assert result["rows"][1] == ["Zed", None, None, "", None, 5]
    assert NESTED["columns"][1] == "address"


def test_objects_used_as_a_map_stay_together():
    rows = [[{f"k{i}{j}": 1 for j in range(10)}] for i in range(3)]
    assert laid_out({"columns": ["m"], "rows": rows})["columns"] == ["m"]


def test_a_csv_holds_no_formulas():
    rows = [["=1+1", "+47 123 456"], ["@SUM(A1)", "-5"], ["+cmd|x", "a=b"], [-5, 2.5]]
    text = csv_file({"columns": ["=a", "b"], "rows": rows}).decode()
    assert text.splitlines() == [
        "'=a,b", "'=1+1,+47 123 456", "'@SUM(A1),-5", "'+cmd|x,a=b", "-5,2.5",
    ]  # fmt: skip


def test_records_are_a_table_and_not_a_chart():
    days = [f"2026-01-{d:02d}" for d in range(1, 7)]
    listed = [[f"thing {i}", i * 2.5, day] for i, day in enumerate(days)]
    assert choose_chart(["name", "price", "added"], listed).kind == "none"
    sales = [[i, day, i % 4] for i, day in enumerate(days)]
    assert choose_chart(["id", "sold_at", "qty"], sales).kind == "none"
    assert choose_chart(["sold_at", "qty"], [r[1:] for r in sales]).kind == "line"


def test_a_question_is_repeated_only_when_it_was_understood_differently():
    assert not reworded("How many customers?", "how many customers")
    assert not reworded("How many?", None)
    assert reworded("And active?", "How many active customers are there?")


def test_names_in_a_chart_are_shown_as_they_are_and_short():
    assert short_name(without_tags("<b>Bold</b> & co")) == (
        "&lt;b&gt;Bold&lt;/b&gt; &amp; co"
    )
    assert len(short_name("word " * 40)) <= LONGEST_NAME


def test_coordinates_are_not_drawn_as_amounts():
    rows = [["Ana", 1.5, -2.5], ["Zed", 6.0, -8.0]]
    columns = ["name", "address.geo.lat", "address.geo.lng"]
    assert choose_chart(columns, rows).kind == "none"


def test_charts_do_not_go_through_orjson(monkeypatch):
    """Charts always use Python's own JSON writer."""
    import orjson
    import plotly.express as px
    import plotly.io

    import ui.charts  # noqa: F401  (chooses the writer)

    def refuse(*args, **kwargs):
        raise AssertionError("orjson was used")

    monkeypatch.setattr(orjson, "dumps", refuse)
    figure = px.bar(x=["a", "b"], y=[1, 2])

    assert '"a"' in plotly.io.to_json(figure, validate=False)


@pytest.mark.parametrize(
    ("value", "shown"),
    [
        (float("nan"), "NaN"),
        (float("-inf"), "-Infinity"),
        (Decimal("NaN"), "NaN"),
        (Decimal("Infinity"), "Infinity"),
        ([1.5, float("nan"), None], [1.5, "NaN", None]),
        ({"a": float("inf")}, {"a": "Infinity"}),
    ],
)
def test_what_is_not_a_number_does_not_look_missing(value, shown):
    result = QueryResult(columns=["d"], rows=[[value], [None]], row_count=2)
    assert json.loads(result.model_dump_json())["rows"] == [[shown], [None]]


def test_a_chart_leaves_out_what_it_has_no_place_for():
    result = {
        "columns": ["shop", "amount"],
        "rows": [["A", 1.5], ["B", "NaN"], ["C", "-Infinity"], ["D", 4]],
        "row_count": 4,
    }
    frame = result_frame(result)
    spec = choose_chart(list(frame.columns), result["rows"])
    assert (spec.kind, spec.y) == ("bar", ["amount"])
    drawn = draw_chart(frame, spec).data[0].y
    assert [None if math.isnan(v) else v for v in drawn] == [1.5, None, None, 4]
    assert csv_file(result).decode().split() == [
        "shop,amount", "A,1.5", "B,NaN", "C,-Infinity", "D,4",
    ]  # fmt: skip


def test_a_column_of_nothing_but_nan_is_shown_as_a_table():
    assert choose_chart(["n"], [["NaN"]]).kind == "none"


def test_the_sentence_about_a_chart_leaves_them_out_too():
    rows = [[f"S{i}", i + 0.5] for i in range(8)]
    result = {"columns": ["shop", "amount"], "rows": rows, "row_count": 8}
    said = chart_sentence(result)
    odd = [["X", "NaN"], ["Y", "Infinity"], ["Z", "-Infinity"], ["W", None]]
    assert said and chart_sentence({**result, "rows": odd + rows}) == said
    assert chart_sentence({**result, "rows": odd}) is None
    assert spoken_answer({"result": {**result, "rows": odd + rows, "row_count": 12}})


LONG_ID = 1000123456789012345


@pytest.mark.parametrize("ids", [[LONG_ID, None, 42], [None, LONG_ID, 42]])
def test_long_ids_keep_every_digit_beside_an_empty_cell(ids):
    result = {"columns": ["id", "n"], "rows": [[id_, 1.5] for id_ in ids]}
    frame = result_frame(result)
    assert [None if pd.isna(i) else int(i) for i in frame["id"]] == ids
    written = ["" if id_ is None else str(id_) for id_ in ids]
    lines = csv_file(result).decode().splitlines()
    assert lines == ["id,n", *(f"{id_},1.5" for id_ in written)]


def test_other_columns_keep_their_types():
    rows = [[1, 1.5, True, "a", None], [2, None, False, None, None]]
    frame = result_frame({"columns": list("abcde"), "rows": rows})
    types = [str(kind) for kind in frame.dtypes]
    assert types == ["int64", "float64", "bool", "str", "object"]
    assert result_frame({"columns": ["a", "b"], "rows": []}).shape == (0, 2)


@pytest.mark.parametrize("number", [Decimal, float])
def test_a_year_that_was_computed_is_no_amount(number):
    rows = [[number(2025), number(12), 35], [number(2026), number(1), 171]]
    columns = ["year", "month", "orders"]
    result = QueryResult(columns=columns, rows=rows, row_count=2)
    sent = result.model_dump(mode="json")["rows"]
    assert str(sent) == "[[2025, 12, 35], [2026, 1, 171]]"
    assert choose_chart(columns, sent).y == ["orders"]


def test_a_month_of_something_is_a_month():
    rows = [[2025, 12, 35], *([2026, month, 100 + month] for month in range(1, 13))]
    chart = choose_chart(["order_year", "order_month", "orders"], rows)
    assert (chart.kind, chart.x, chart.color) == ("bar", "order_month", "order_year")
    chart = choose_chart(["signup_hour", "users"], [[8, 120], [9, 340], [10, 90]])
    assert (chart.x, chart.y) == ("signup_hour", ["users"])


@pytest.mark.parametrize(
    "name", ["orders_per_month", "sales_last_month", "avg_items_by_day", "orders_today"]
)
def test_an_amount_of_a_month_is_no_month(name):
    chart = choose_chart(["shop", name], [["A", 3], ["B", 5], ["C", 1]])
    assert (chart.x, chart.y) == ("shop", [name])
