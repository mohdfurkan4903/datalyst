"""Finds groups that are split by something the result doesn't show."""

import pytest

from datalyst.agent import AnalystAgent
from datalyst.catalog.query_tables import split_groups
from datalyst.core.models import Column, DataSchema, Table
from tests.unit.fakes import FakeDataSource, RecordingLLM, sql_reply


def _table(name, *columns):
    return Table(
        schema_name="public",
        name=name,
        primary_key=["id"],
        columns=[Column(name=each, data_type="text") for each in ("id", *columns)],
    )


SHOP = DataSchema(
    tables=[
        _table("customers", "name", "country"),
        _table("orders", "customer_id", "status", "ordered_at", "total"),
    ]
)
FIRST_ORDERS = "(SELECT customer_id, MIN(ordered_at) AS first FROM orders GROUP BY 1) f"
PER_CUSTOMER = """(SELECT customer_id, COUNT(*) AS orders, SUM(total) AS revenue
    FROM orders GROUP BY customer_id) p ON p.customer_id = c.id"""
BY_MONTH = "SELECT to_char(first, 'YYYY-MM') AS month, COUNT(*) FROM"


@pytest.mark.parametrize(
    "sql",
    [
        f"{BY_MONTH} {FIRST_ORDERS} GROUP BY first",
        "SELECT to_char(ordered_at, 'YYYY-MM'), COUNT(*) FROM orders GROUP BY ordered_at",
        """SELECT o.status, date_trunc('month', o.ordered_at), SUM(o.total)
        FROM orders o GROUP BY o.status, o.ordered_at""",
        "SELECT extract(year FROM ordered_at) y, COUNT(*) FROM orders GROUP BY ordered_at",
    ],
)
def test_finds_months_that_are_split_by_the_exact_time(sql):
    assert "exact time" in split_groups(sql, SHOP)


def test_finds_countries_that_are_split_by_a_count():
    sql = f"""SELECT c.country, p.orders, SUM(p.revenue) FROM customers c
        LEFT JOIN {PER_CUSTOMER} GROUP BY c.country, p.orders"""
    assert "GROUP BY p.orders" in split_groups(sql, SHOP)


@pytest.mark.parametrize(
    "sql",
    [
        f"{BY_MONTH} {FIRST_ORDERS} GROUP BY 1",
        f"{BY_MONTH} {FIRST_ORDERS} GROUP BY month",
        f"{BY_MONTH} {FIRST_ORDERS} GROUP BY to_char(first, 'YYYY-MM')",
        # It is a month already.
        """SELECT to_char(m, 'YYYY-MM'), SUM(n) FROM (SELECT date_trunc('month',
        ordered_at) AS m, COUNT(*) AS n FROM orders GROUP BY 1) t GROUP BY m""",
        # One row for each order, and each time with its year.
        """SELECT o.id, to_char(o.ordered_at, 'YYYY-MM'), SUM(o.total) FROM orders o
        GROUP BY o.id, o.ordered_at""",
        """SELECT ordered_at, extract(year FROM ordered_at), COUNT(*) FROM orders
        GROUP BY ordered_at""",
        "SELECT to_char(ordered_at, 'YYYY-MM-DD'), COUNT(*) FROM orders GROUP BY ordered_at",
        # One row for each customer.
        f"""SELECT c.name, p.orders, SUM(p.revenue) FROM customers c
        JOIN {PER_CUSTOMER} GROUP BY c.id, c.name, p.orders""",
        # How many customers have each number of orders.
        f"""SELECT c.country, p.orders, COUNT(*) FROM customers c
        JOIN {PER_CUSTOMER} GROUP BY c.country, p.orders""",
        # The total has one row for each group.
        """SELECT c.country, t.total, AVG(o.total) FROM customers c
        JOIN orders o ON o.customer_id = c.id JOIN (SELECT country, COUNT(*) AS total
        FROM customers GROUP BY country) t ON t.country = c.country
        GROUP BY c.country, t.total""",
        "not a query (",
    ],
)
def test_leaves_right_groups_alone(sql):
    assert split_groups(sql, SHOP) is None


def test_leaves_mongodb_alone():
    assert split_groups('{"collection": "orders"}', SHOP, "mongodb") is None


def test_the_agent_asks_once_to_correct_it():
    wrong = f"{BY_MONTH} {FIRST_ORDERS} GROUP BY first"
    right = f"{BY_MONTH} {FIRST_ORDERS} GROUP BY month"
    datasource = FakeDataSource()
    llm = RecordingLLM(sql_reply(wrong), sql_reply(right))

    state = AnalystAgent(llm, datasource).run("First orders per month?", SHOP)

    assert state["attempts"] == 2
    assert "exact time" in llm.prompts[-1]
