"""Finds figures calculated for single items instead of orders, or once per customer."""

import pytest

from datalyst.catalog.query_tables import wrong_level
from datalyst.core.models import Column, DataSchema, ForeignKey, Table


def _table(name, *columns, **links):
    return Table(
        schema_name="public",
        name=name,
        primary_key=["id"],
        columns=[Column(name=each, data_type="integer") for each in ("id", *columns)],
        foreign_keys=[
            ForeignKey(
                column=column,
                references_table=f"public.{table}",
                references_column="id",
            )
            for column, table in links.items()
        ],
    )


SHOP = DataSchema(
    tables=[
        _table("customers", "country"),
        _table("products", "category", "price"),
        _table("orders", "customer_id", "status", "total", customer_id="customers"),
        _table(
            "order_items",
            "order_id",
            "product_id",
            "quantity",
            "unit_price",
            order_id="orders",
            product_id="products",
        ),
    ]
)
ITEMS = "FROM orders o JOIN order_items i ON i.order_id = o.id"


@pytest.mark.parametrize(
    "sql",
    [
        f"SELECT AVG(i.quantity) AS avg_units_per_order {ITEMS}",
        f"SELECT ROUND(AVG(i.quantity * i.unit_price), 2) AS average_order_value {ITEMS}",
        "SELECT AVG(quantity) AS units_per_order FROM order_items",
        f"SELECT SUM(i.quantity) * 1.0 / COUNT(*) AS avg_units_per_order {ITEMS}",
        f"SELECT o.status, AVG(i.unit_price) AS avg_order_value {ITEMS} GROUP BY o.status",
        "SELECT AVG(total) AS average_revenue_per_customer FROM orders",
        f"""SELECT PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY i.quantity * i.unit_price)
        AS median_order_value {ITEMS}""",
        f"SELECT MEDIAN(i.quantity) AS median_units_per_order {ITEMS}",
        f"SELECT MAX(i.quantity * i.unit_price) AS highest_order_value {ITEMS}",
    ],
)
def test_finds_an_average_of_single_items_that_is_named_after_orders(sql):
    assert "is calculated from single rows of" in wrong_level(sql, "", SHOP)


def test_finds_an_average_that_the_question_wants_per_order():
    sql = f"SELECT AVG(i.quantity) AS average {ITEMS}"
    problem = wrong_level(sql, "Average number of units per order?", SHOP)
    assert problem == (
        "AVG(i.quantity) AS average is calculated from single rows of order_items, not "
        "of orders: one row of orders can have several rows of order_items."
    )


@pytest.mark.parametrize(
    "sql",
    [
        f"SELECT AVG(i.quantity) AS average_quantity {ITEMS}",
        f"SELECT AVG(i.unit_price) AS average_order_item_price {ITEMS}",
        "SELECT AVG(total) AS average_order_value FROM orders",
        "SELECT MAX(status) AS last_customer_status FROM orders",
        f"SELECT o.id, AVG(i.unit_price) AS avg_order_price {ITEMS} GROUP BY o.id",
        "SELECT order_id, AVG(unit_price) AS order_price FROM order_items GROUP BY order_id",
        f"SELECT SUM(i.quantity) / COUNT(DISTINCT o.id) AS units_per_order {ITEMS}",
        """SELECT AVG(units) AS units_per_order FROM (SELECT order_id,
        SUM(quantity) AS units FROM order_items GROUP BY order_id) t""",
    ],
)
def test_leaves_right_figures_alone(sql):
    assert wrong_level(sql, "", SHOP) is None


def test_leaves_an_average_alone_when_the_question_names_its_rows():
    sql = """SELECT c.country, AVG(o.total) AS average FROM orders o
        JOIN customers c ON c.id = o.customer_id GROUP BY c.country"""
    question = "Average order value per customer country"
    assert wrong_level(sql, question, SHOP) is None


@pytest.mark.parametrize(
    "sql",
    [
        """SELECT COUNT(DISTINCT customer_id) AS customers FROM orders
        GROUP BY customer_id HAVING COUNT(*) > 3""",
        "SELECT COUNT(*) FROM orders GROUP BY customer_id HAVING COUNT(*) > 3",
        "SELECT SUM(total), COUNT(*) FROM orders GROUP BY customer_id",
    ],
)
def test_finds_a_figure_for_each_group_without_the_group(sql):
    problem = wrong_level(sql, "", SHOP)
    assert "once for every customer_id" in problem


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT customer_id, COUNT(*) FROM orders GROUP BY customer_id",
        "SELECT UPPER(status) || COUNT(*) FROM orders GROUP BY status",
        "SELECT COUNT(*) FROM orders GROUP BY customer_id ORDER BY 1 DESC LIMIT 1",
        "SELECT AVG(COUNT(*)) OVER () FROM orders GROUP BY customer_id",
        "SELECT MIN(status), COUNT(*) FROM orders GROUP BY status",
        """SELECT COUNT(*) FROM (SELECT customer_id FROM orders
        GROUP BY customer_id HAVING COUNT(*) > 3) t""",
        "SELECT AVG(n) FROM (SELECT COUNT(*) AS n FROM orders GROUP BY customer_id) t",
        "SELECT COUNT(*) FROM orders",
    ],
)
def test_leaves_figures_alone_that_say_what_they_are_about(sql):
    assert wrong_level(sql, "", SHOP) is None


def test_leaves_queries_alone_that_it_cannot_read():
    assert wrong_level("db.orders.aggregate([])", "", SHOP, "mongodb") is None
    assert wrong_level("SELECT FROM WHERE", "", SHOP) is None
