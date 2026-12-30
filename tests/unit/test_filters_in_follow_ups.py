"""A follow-up such as "Only the top 2" keeps the filter of the figure it is about."""

import pytest

from datalyst.agent import AnalystAgent
from datalyst.catalog.query_tables import Asked, filter_from_note
from datalyst.core.models import Turn
from tests.unit.fakes import FakeDataSource, RecordingLLM, sql_reply
from tests.unit.test_filters_from_notes import SHOP

REVENUE = """SELECT kind, SUM(total) AS revenue FROM orders
    WHERE status IN ('paid', 'shipped') GROUP BY kind"""
PAID_ORDERS = "SELECT COUNT(*) FROM orders WHERE status = 'paid'"


def check(question, sql, earlier):
    return filter_from_note(sql, Asked(question, earlier=[earlier]), SHOP)


@pytest.mark.parametrize(
    ("question", "sql", "earlier"),
    [
        ("Only the top 2", f"{REVENUE} ORDER BY revenue DESC LIMIT 2", REVENUE),
        (
            "And the average?",
            f"SELECT AVG(o.revenue) FROM ({REVENUE}) o",
            REVENUE,
        ),
        ("By kind", f"SELECT kind, {PAID_ORDERS[7:]} GROUP BY kind", PAID_ORDERS),
    ],
)
def test_the_same_figure_keeps_its_filter(question, sql, earlier):
    assert check(question, sql, earlier) is None


@pytest.mark.parametrize(
    ("question", "sql", "earlier"),
    [
        # Another figure than before.
        ("How many orders are there?", PAID_ORDERS, PAID_ORDERS),
        ("How many orders are there?", PAID_ORDERS, REVENUE),
        # The filter is new: the earlier query had none.
        (
            "Only the top 2",
            f"{REVENUE} LIMIT 2",
            "SELECT SUM(total) AS revenue FROM orders",
        ),
        ("Only the top 2", f"{REVENUE} LIMIT 2", "not a query"),
    ],
)
def test_other_filters_are_questioned(question, sql, earlier):
    assert check(question, sql, earlier)


def test_the_agent_knows_the_queries_of_the_chat():
    revenue = REVENUE.replace("total", "id")  # a column that the table has
    follow_up = f"{revenue} ORDER BY revenue DESC LIMIT 2"
    datasource = FakeDataSource()
    llm = RecordingLLM(sql_reply(follow_up))
    turns = [Turn(question="Revenue per kind", query=revenue)]

    state = AnalystAgent(llm, datasource).run("Only the top 2", SHOP, turns=turns)

    assert state["attempts"] == 1
    assert "status IN ('paid', 'shipped')" in datasource.executed[0]
