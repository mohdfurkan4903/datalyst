"""Finds averages and totals that leave out equal values."""

import pytest

from datalyst.agent import AnalystAgent
from datalyst.catalog.query_tables import dropped_values
from datalyst.core.models import Column, DataSchema, Table
from tests.unit.fakes import FakeDataSource, RecordingLLM, sql_reply

ITEMS = DataSchema(
    tables=[
        Table(
            schema_name="public",
            name="items",
            columns=[
                Column(name="order_id", data_type="integer"),
                Column(name="product_id", data_type="integer"),
            ],
        )
    ]
)
PER_ORDER = """SELECT {figure} FROM (SELECT order_id, COUNT(DISTINCT product_id) AS n
    FROM items GROUP BY order_id) t"""


@pytest.mark.parametrize("figure", ["AVG(DISTINCT n)", "ROUND(SUM(DISTINCT n), 2)"])
def test_finds_figures_without_equal_values(figure):
    assert "equal values only once" in dropped_values(PER_ORDER.format(figure=figure))


@pytest.mark.parametrize("figure", ["AVG(n)", "SUM(n)", "COUNT(DISTINCT n)"])
def test_leaves_other_figures_alone(figure):
    assert dropped_values(PER_ORDER.format(figure=figure)) is None


@pytest.mark.parametrize(
    ("sql", "dialect"), [("not a query (", "postgres"), ("{}", "mongodb")]
)
def test_leaves_what_it_cannot_read_alone(sql, dialect):
    assert dropped_values(sql, dialect) is None


def test_the_agent_asks_once_to_correct_it():
    wrong, right = (PER_ORDER.format(figure=f) for f in ("AVG(DISTINCT n)", "AVG(n)"))
    datasource = FakeDataSource()
    llm = RecordingLLM(sql_reply(wrong), sql_reply(right))

    state = AnalystAgent(llm, datasource).run("Products per order?", ITEMS)

    assert state["attempts"] == 2
    assert "Write AVG(n)" in llm.prompts[-1]
