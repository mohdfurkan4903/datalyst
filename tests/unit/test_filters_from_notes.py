"""Finds a filter that comes from a note about another figure than the one asked for."""

import pytest

from datalyst.catalog.query_tables import Asked, filter_from_note
from datalyst.core.models import (
    Column,
    DataSchema,
    GlossaryTerm,
    Table,
    VerifiedQuery,
)

NOTE = "Lifecycle state; only paid and shipped orders count as revenue"


def _table(name, about=None, **notes):
    columns = [
        Column(name=column, data_type="text", description=note)
        for column, note in notes.items()
    ]
    return Table(schema_name="public", name=name, description=about, columns=columns)


SHOP = DataSchema(
    tables=[
        _table("customers", id=None, country="Country the customer lives in"),
        _table("orders", id=None, customer_id=None, status=NOTE, kind=None),
        _table("invoices", id=None, state="P = posted. Spend is from posted invoices"),
        _table("payments", "Only settled payments are income", id=None, step=None),
    ]
)
PAID = "SELECT COUNT(*) FROM public.orders o WHERE o.status IN ('paid', 'shipped')"


@pytest.mark.parametrize(
    ("question", "sql"),
    [
        ("How many orders are there per month?", PAID),
        ("Total number of orders", "SELECT COUNT(*) FROM orders WHERE status = 'paid'"),
        (
            "How many customers ordered?",
            """SELECT COUNT(*) FROM customers c JOIN orders o ON o.customer_id = c.id
            AND o.status IN ('paid', 'shipped')""",
        ),
        (
            "How many customers ordered twice?",
            """WITH t AS (SELECT customer_id FROM orders WHERE status NOT IN ('paid'))
            SELECT COUNT(*) FROM t""",
        ),
        ("How many invoices?", "SELECT COUNT(*) FROM invoices WHERE state = 'P'"),
        ("How many payments?", "SELECT COUNT(*) FROM payments WHERE step = 'settled'"),
        ("What number of total orders is there?", PAID),
    ],
)
def test_finds_a_filter_nobody_asked_for(question, sql):
    assert filter_from_note(sql, Asked(question), SHOP)


@pytest.mark.parametrize(
    ("question", "sql"),
    [
        ("Total revenue per month", PAID),
        ("REVENUES by month", PAID),
        ("How many paid orders are there?", PAID),
        ("How many posted invoices?", "SELECT COUNT(*) FROM invoices WHERE state='P'"),
        ("How many orders?", "SELECT COUNT(*) FROM orders"),
        ("How many orders?", "SELECT COUNT(*) FROM orders WHERE kind = 'paid'"),
        ("How many orders?", "SELECT COUNT(*) FROM orders WHERE status = 'pending'"),
        ("How many from India?", "SELECT 1 FROM customers WHERE country = 'India'"),
        (
            "Orders per month",
            "SELECT COUNT(*), SUM(CASE WHEN status = 'paid' THEN 1 END) FROM orders",
        ),
        ("How many orders?", "SELECT COUNT(* FROM"),
    ],
)
def test_leaves_other_queries_alone(question, sql):
    assert filter_from_note(sql, Asked(question), SHOP) is None


BOTH = """SELECT COUNT(DISTINCT o.id) AS orders, SUM(o.total) AS revenue
    FROM orders o WHERE o.status IN ('paid', 'shipped')"""


@pytest.mark.parametrize(
    "sql",
    [
        BOTH,
        """WITH t AS (SELECT id, SUM(total) AS total FROM orders
        WHERE status = 'paid' GROUP BY id) SELECT COUNT(*), SUM(total) FROM t""",
    ],
)
def test_finds_a_filter_that_also_changes_a_count_beside_the_figure(sql):
    assert filter_from_note(sql, Asked("Number of orders and revenue"), SHOP)


@pytest.mark.parametrize(
    ("question", "sql"),
    [
        ("Number of paid orders and their revenue", BOTH),
        (
            "Average revenue of an order",
            "SELECT SUM(total) / COUNT(*) FROM orders WHERE status = 'paid'",
        ),
        (
            "Number of orders and revenue",
            """SELECT COUNT(*), SUM(CASE WHEN status = 'paid' THEN total END)
            FROM orders""",
        ),
        (
            "Revenue, number of orders and average order value",
            """SELECT SUM(total), COUNT(*), AVG(total) FROM orders
            WHERE status = 'paid'""",
        ),
        (
            "Revenue, number of orders and revenue per order",
            """SELECT SUM(total), COUNT(*), SUM(total) / COUNT(*) FROM orders
            WHERE status = 'paid'""",
        ),
        (
            "How many orders count as revenue?",
            "SELECT COUNT(*) FROM orders WHERE status = 'paid'",
        ),
    ],
)
def test_leaves_the_figure_of_the_note_alone(question, sql):
    assert filter_from_note(sql, Asked(question), SHOP) is None


@pytest.mark.parametrize(
    "note",
    [
        "Rows with status test are made by developers",
        "Never count test and paid orders",
        "Always leave out orders that are not paid",
        "Ignore paid orders, they are copies",
    ],
)
def test_leaves_a_note_about_every_figure_alone(note):
    schema = DataSchema(tables=[_table("orders", id=None, status=note)])
    for value in ("test", "paid"):
        sql = f"SELECT COUNT(*) FROM orders WHERE status <> '{value}'"
        assert filter_from_note(sql, Asked("How many orders?"), schema) is None


NO_NOTES = DataSchema(
    tables=[_table("orders", id=None, status=None, total=None, customer_id=None)]
)
REVENUE = GlossaryTerm(term="revenue", definition="Paid orders.")
BUYERS = GlossaryTerm(term="buyer", definition="A customer with a paid order")
PAID_AND_COUNT = """SELECT COUNT(id) AS order_count, SUM(total) AS revenue
    FROM orders WHERE status = 'paid'"""


def test_a_business_term_does_not_change_a_count_beside_it():
    asked = Asked("Number of orders and revenue", terms=[REVENUE])
    found = filter_from_note(PAID_AND_COUNT, asked, NO_NOTES)
    assert "revenue: Paid orders." in found


@pytest.mark.parametrize(
    ("asked", "sql"),
    [
        (
            Asked("Number of paid orders and revenue", terms=[REVENUE]),
            PAID_AND_COUNT,
        ),
        (
            Asked("Revenue", terms=[REVENUE]),
            "SELECT SUM(total) FROM orders WHERE status = 'paid'",
        ),
        (
            Asked("Number of buyers and what they paid", terms=[BUYERS]),
            """SELECT COUNT(DISTINCT customer_id) AS buyers, SUM(total) AS amount
            FROM orders WHERE status = 'paid'""",
        ),
        (
            Asked("Number of buyers", terms=[BUYERS]),
            "SELECT COUNT(DISTINCT customer_id) FROM orders WHERE status = 'paid'",
        ),
        (
            Asked(
                "Number of orders and revenue",
                terms=[REVENUE],
                examples=[VerifiedQuery(question="Orders", sql=PAID_AND_COUNT)],
            ),
            PAID_AND_COUNT,
        ),
    ],
)
def test_a_business_term_or_example_is_followed(asked, sql):
    assert filter_from_note(sql, asked, NO_NOTES) is None


TWO_PARTS = """WITH counted AS (SELECT kind, COUNT(*) AS order_count
        FROM orders {filter} GROUP BY kind),
    earned AS (SELECT kind, SUM(total) AS revenue
        FROM orders WHERE status = 'paid' GROUP BY kind)
    SELECT c.kind, c.order_count, e.revenue
    FROM counted c JOIN earned e ON e.kind = c.kind"""


def test_finds_the_filter_of_a_count_with_its_own_subquery():
    asked = Asked("Number of orders and revenue per kind", terms=[REVENUE])
    sql = TWO_PARTS.format(filter="WHERE status = 'paid'")
    assert filter_from_note(sql, asked, SHOP)


COUNTED_LATER = """WITH counted AS (SELECT id, kind FROM orders {filter}),
    earned AS (SELECT kind, SUM(total) AS revenue FROM orders
        WHERE status = 'paid' GROUP BY kind)
    SELECT c.kind, COUNT(c.id) AS orders, e.revenue
    FROM counted c JOIN earned e ON e.kind = c.kind GROUP BY c.kind, e.revenue"""


PER_CUSTOMER = """SELECT c.country, {shown}, SUM(r.revenue) FROM customers c
    LEFT JOIN (SELECT customer_id, COUNT(*) AS orders FROM orders {filter}
    GROUP BY 1) n ON n.customer_id = c.id
    LEFT JOIN (SELECT customer_id, SUM(total) AS revenue FROM orders
    WHERE status = 'paid' GROUP BY 1) r ON r.customer_id = c.id GROUP BY c.country"""


@pytest.mark.parametrize(
    "shown", ["COALESCE(n.orders, 0)", "SUM(n.orders)", "COALESCE(SUM(n.orders), 0)"]
)
def test_finds_the_filter_of_a_count_that_is_added_up_or_filled(shown):
    asked = Asked("Number of orders and revenue per country", terms=[REVENUE])
    paid_only = PER_CUSTOMER.format(shown=shown, filter="WHERE status = 'paid'")
    assert filter_from_note(paid_only, asked, SHOP)
    all_orders = PER_CUSTOMER.format(shown=shown, filter="")
    assert filter_from_note(all_orders, asked, SHOP) is None


def test_finds_the_filter_of_rows_that_are_counted_later():
    asked = Asked("Number of orders and revenue per kind", terms=[REVENUE])
    sql = COUNTED_LATER.format(filter="WHERE status = 'paid'")
    assert filter_from_note(sql, asked, SHOP)


@pytest.mark.parametrize("sql", [TWO_PARTS, COUNTED_LATER])
def test_leaves_the_filter_of_the_revenue_alone(sql):
    asked = Asked("Number of orders and revenue per kind", terms=[REVENUE])
    assert filter_from_note(sql.format(filter=""), asked, SHOP) is None


def test_leaves_a_count_alone_that_is_limited_by_a_total():
    asked = Asked("How many customers have a revenue over 100?", terms=[REVENUE])
    sql = """SELECT COUNT(*) FROM (SELECT customer_id FROM orders
        WHERE status = 'paid' GROUP BY customer_id HAVING SUM(total) > 100) t"""
    assert filter_from_note(sql, asked, SHOP) is None


def test_says_which_filter_and_which_note():
    found = filter_from_note(PAID, Asked("How many orders?"), SHOP)
    assert "o.status IN ('paid', 'shipped')" in found
    assert NOTE in found


@pytest.mark.parametrize(
    ("dialect", "sql"),
    [
        ("tsql", "SELECT COUNT(*) FROM [orders] WHERE [status] IN (N'paid')"),
        ("mysql", "SELECT COUNT(*) FROM `orders` WHERE `status` = 'paid'"),
        ("oracle", "SELECT COUNT(*) FROM orders WHERE status = 'paid'"),
        ("clickhouse", "SELECT count() FROM orders WHERE status = 'paid'"),
    ],
)
def test_works_for_each_database(dialect, sql):
    assert filter_from_note(sql, Asked("How many orders?"), SHOP, dialect)


def test_leaves_mongodb_alone():
    query = "db.orders.countDocuments({status: 'paid'})"
    assert filter_from_note(query, Asked("How many orders?"), SHOP, "mongodb") is None
