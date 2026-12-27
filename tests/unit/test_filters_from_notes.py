"""Finds a filter that comes from a note about another figure than the one asked for."""

import pytest

from datalyst.catalog.query_tables import filter_from_note
from datalyst.core.models import Column, DataSchema, Table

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
    assert filter_from_note(sql, question, SHOP)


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
    assert filter_from_note(sql, question, SHOP) is None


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
        assert filter_from_note(sql, "How many orders?", schema) is None


def test_says_which_filter_and_which_note():
    found = filter_from_note(PAID, "How many orders?", SHOP)
    assert "o.status IN ('paid', 'shipped')" in found
    assert NOTE in found


def test_leaves_mongodb_alone():
    query = "db.orders.countDocuments({status: 'paid'})"
    assert filter_from_note(query, "How many orders?", SHOP, "mongodb") is None
