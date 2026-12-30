"""Totals and averages of rows that a join has repeated."""

import pytest

from datalyst.catalog.query_tables import repeated_rows
from datalyst.core.models import Column, ColumnProfile, DataSchema, ForeignKey, Table


def table(name, *columns, links=(), unique=()):
    return Table(
        schema_name="public",
        name=name,
        columns=[
            Column(
                name=column,
                data_type="integer",
                profile=ColumnProfile(unique=column in unique),
            )
            for column in columns
        ],
        primary_key=["id"],
        foreign_keys=[
            ForeignKey(
                column=column,
                references_table=f"public.{other}",
                references_column="id",
            )
            for column, other in links
        ],
    )


SHOP = DataSchema(
    tables=[
        table("customers", "id", "country", "credit", links=[("country", "countries")]),
        table(
            "orders",
            "id",
            "customer_id",
            "status",
            "shipping",
            links=[("customer_id", "customers")],
        ),
        table(
            "order_items",
            "id",
            "order_id",
            "product_id",
            "quantity",
            "unit_price",
            links=[("order_id", "orders"), ("product_id", "products")],
        ),
        table(
            "invoices",
            "id",
            "order_id",
            "amount",
            links=[("order_id", "orders")],
            unique=["order_id"],
        ),
        table("countries", "id"),
        table("products", "id", "price", "country", links=[("country", "countries")]),
        table(
            "bonuses",
            "id",
            "customer_id",
            "points",
            links=[("customer_id", "customers")],
        ),
        table("payments", "id", "order_id", "paid", links=[("order_id", "orders")]),
        table(
            "shipped_items",
            "id",
            "order_id",
            "product_id",
            "pieces",
            links=[("order_id", "orders"), ("product_id", "products")],
        ),
    ]
)
TOTALS = (
    "SELECT order_id, SUM(quantity * unit_price) AS total FROM order_items GROUP BY"
)

REPEATED = {
    "average of a subquery": f"""SELECT COUNT(DISTINCT o.id), AVG(t.total)
        FROM public.orders o JOIN public.order_items oi ON o.id = oi.order_id
        JOIN ({TOTALS} order_id) t ON o.id = t.order_id""",
    "group by position": f"""SELECT AVG(t.total) FROM orders o
        JOIN order_items oi ON o.id = oi.order_id
        JOIN ({TOTALS} 1) t ON o.id = t.order_id""",
    "average of a WITH": f"""WITH t AS ({TOTALS} order_id) SELECT AVG(t.total)
        FROM orders o JOIN order_items oi ON o.id = oi.order_id
        JOIN t ON t.order_id = o.id""",
    "count of a key": """SELECT o.status, COUNT(o.id), SUM(oi.quantity)
        FROM orders o LEFT JOIN order_items oi ON oi.order_id = o.id GROUP BY o.status""",
    "count with a condition": """SELECT COUNT(CASE WHEN o.status = 'paid' THEN o.id END)
        FROM orders o JOIN order_items oi ON oi.order_id = o.id""",
    "total of a column": """SELECT SUM(o.shipping) FROM orders o
        JOIN order_items oi ON oi.order_id = o.id""",
    "total for each order": """SELECT o.id, SUM(o.shipping) FROM orders o
        JOIN order_items oi ON oi.order_id = o.id GROUP BY o.id""",
    "join in WHERE": """SELECT SUM(o.shipping) FROM orders o, order_items oi
        WHERE oi.order_id = o.id""",
    "without other names": """SELECT AVG(Customers.credit) FROM customers
        JOIN orders ON orders.customer_id = customers.id""",
    "inside a subquery": """SELECT x.n FROM (SELECT COUNT(o.id) AS n FROM orders o
        JOIN order_items oi ON oi.order_id = o.id) x""",
}

TWO_LISTS = """FROM orders o JOIN order_items oi ON oi.order_id = o.id
    JOIN payments p ON p.order_id = o.id"""
REPEATED |= {
    "items for each payment": f"SELECT SUM(oi.quantity) {TWO_LISTS}",
    "payments for each item": f"SELECT o.status, SUM(p.paid) {TWO_LISTS} GROUP BY 1",
    "counted items for each payment": f"SELECT o.id, COUNT(oi.id) {TWO_LISTS} GROUP BY 1",
    "items and payments without their order": """SELECT SUM(oi.quantity)
        FROM order_items oi JOIN payments p ON p.order_id = oi.order_id""",
}

REPEATED |= {
    "items for each bonus of the customer": """SELECT SUM(oi.quantity)
        FROM order_items oi JOIN orders o ON o.id = oi.order_id
        JOIN customers c ON c.id = o.customer_id
        JOIN bonuses b ON b.customer_id = c.id""",
    "items for each bonus, without the customer": """SELECT SUM(oi.quantity)
        FROM order_items oi JOIN orders o ON o.id = oi.order_id
        JOIN bonuses b ON b.customer_id = o.customer_id""",
}

REPEATED |= {
    "rows called orders": """SELECT COUNT(*) AS order_count, SUM(oi.quantity) AS units
        FROM orders o JOIN order_items oi ON oi.order_id = o.id""",
    "rows called orders, from the items": """SELECT COUNT(1) AS "Total orders"
        FROM order_items i JOIN orders o ON o.id = i.order_id""",
    "rows called customers": """SELECT c.country, COUNT(*) AS customers
        FROM customers c JOIN orders o ON o.customer_id = c.id GROUP BY c.country""",
}
REPEATED |= {
    "average per customer, repeated by items": """SELECT c.id, AVG(o.shipping)
        FROM orders o JOIN customers c ON c.id = o.customer_id
        JOIN order_items oi ON oi.order_id = o.id GROUP BY c.id""",
    "average per own column, repeated by items": """SELECT o.customer_id, AVG(o.shipping)
        FROM orders o JOIN customers c ON c.id = o.customer_id
        JOIN order_items oi ON oi.order_id = o.id GROUP BY o.customer_id""",
    "total per order, repeated by items": """SELECT o.id, SUM(c.credit)
        FROM orders o JOIN customers c ON c.id = o.customer_id
        JOIN order_items oi ON oi.order_id = o.id GROUP BY o.id""",
}
RIGHT = {
    "the customer of each order": """SELECT o.id, AVG(c.credit), SUM(c.credit)
        FROM orders o JOIN customers c ON c.id = o.customer_id GROUP BY o.id""",
    "average of the customer of each order": """SELECT o.id, AVG(c.credit)
        FROM orders o JOIN customers c ON c.id = o.customer_id
        JOIN order_items oi ON oi.order_id = o.id GROUP BY o.id""",
    "rows called items": """SELECT COUNT(*) AS order_item_count
        FROM orders o JOIN order_items oi ON oi.order_id = o.id""",
    "rows called orders, once each": """SELECT c.country, COUNT(*) AS orders
        FROM orders o JOIN customers c ON c.id = o.customer_id GROUP BY c.country""",
    "rows without a name": """SELECT COUNT(*)
        FROM orders o JOIN order_items oi ON oi.order_id = o.id""",
    "rows named after two tables": """SELECT COUNT(*) AS customer_orders
        FROM customers c JOIN orders o ON o.customer_id = c.id""",
    "one order, customer and product for each item": """SELECT c.country,
        SUM(oi.quantity), COUNT(oi.id) FROM order_items oi
        JOIN orders o ON o.id = oi.order_id JOIN products p ON p.id = oi.product_id
        JOIN customers c ON c.id = o.customer_id GROUP BY c.country""",
    "supplier from the customer's country": """SELECT SUM(oi.quantity)
        FROM order_items oi JOIN orders o ON o.id = oi.order_id
        JOIN customers c ON c.id = o.customer_id JOIN products p ON p.id = oi.product_id
        JOIN countries n ON n.id = c.country AND n.id = p.country""",
    "two lists, one row per order": f"""SELECT SUM(t.total), SUM(p.paid) FROM orders o
        JOIN ({TOTALS} order_id) t ON t.order_id = o.id JOIN (SELECT order_id,
        SUM(paid) AS paid FROM payments GROUP BY order_id) p ON p.order_id = o.id""",
    "lists joined by two columns": """SELECT SUM(oi.quantity), SUM(s.pieces)
        FROM order_items oi JOIN shipped_items s
        ON s.order_id = oi.order_id AND s.product_id = oi.product_id""",
    "average of items for each payment, by order": f"""SELECT o.id, AVG(oi.unit_price)
        {TWO_LISTS} GROUP BY o.id""",
    "share of orders by a customer's country": """SELECT
        100.0 * SUM(CASE WHEN c.country = 'DE' THEN 1 ELSE 0 END) / COUNT(o.id),
        COUNT(CASE WHEN c.country IN ('DE', 'FR') THEN 1 END),
        SUM(CASE c.country WHEN 'DE' THEN 1 END)
        FROM orders o JOIN customers c ON c.id = o.customer_id""",
    "count of a column that isn't a key": """SELECT c.country, COUNT(c.country)
        FROM orders o JOIN customers c ON c.id = o.customer_id GROUP BY c.country""",
    "one row per order": f"SELECT COUNT(*), AVG(t.total) FROM ({TOTALS} order_id) t",
    "one row per order, with its order": f"""SELECT COUNT(o.id), AVG(t.total)
        FROM orders o JOIN ({TOTALS} order_id) t ON o.id = t.order_id""",
    "values of the items": """SELECT SUM(oi.quantity), AVG(oi.unit_price), COUNT(oi.id)
        FROM orders o JOIN order_items oi ON oi.order_id = o.id""",
    "counted once": """SELECT COUNT(DISTINCT o.id) FROM orders o
        JOIN order_items oi ON oi.order_id = o.id""",
    "largest": """SELECT MAX(o.shipping) FROM orders o
        JOIN order_items oi ON oi.order_id = o.id""",
    "calculated from both": """SELECT SUM(oi.quantity * o.shipping) FROM orders o
        JOIN order_items oi ON oi.order_id = o.id""",
    "orders of each customer": """SELECT c.country, COUNT(o.id) FROM customers c
        LEFT JOIN orders o ON o.customer_id = c.id GROUP BY c.country""",
    "items of each order": """SELECT o.id FROM orders o
        JOIN order_items oi ON oi.order_id = o.id GROUP BY o.id HAVING COUNT(o.id) > 3""",
    "one invoice per order": """SELECT SUM(o.shipping) FROM orders o
        JOIN invoices i ON i.order_id = o.id""",
    "items only looked at": """SELECT SUM(o.shipping) FROM orders o WHERE EXISTS
        (SELECT 1 FROM order_items oi WHERE oi.order_id = o.id)""",
    "table that isn't known": """SELECT SUM(o.shipping) FROM orders o
        JOIN other x ON x.order_id = o.id""",
    "not SQL": "SELECT FROM WHERE (",
}


@pytest.mark.parametrize("sql", REPEATED.values(), ids=REPEATED)
def test_finds_repeated_rows(sql):
    assert repeated_rows(sql, SHOP)


@pytest.mark.parametrize("sql", RIGHT.values(), ids=RIGHT)
def test_leaves_right_queries_alone(sql):
    assert repeated_rows(sql, SHOP) is None


def test_says_which_rows_have_the_wrong_name():
    problem = repeated_rows(REPEATED["rows called orders"], SHOP)
    assert problem.startswith("COUNT(*) AS order_count uses rows of o several times")


def test_says_what_is_repeated_and_why():
    problem = repeated_rows(REPEATED["average of a subquery"], SHOP)
    assert problem == (
        "AVG(t.total) uses rows of t several times: the join to oi repeats each of "
        "them once for every matching row of oi."
    )


@pytest.mark.parametrize("dialect", ["mysql", "tsql", "oracle", "clickhouse", "duckdb"])
def test_works_for_each_database(dialect):
    assert repeated_rows(REPEATED["count of a key"], SHOP, dialect)


def test_leaves_mongodb_alone():
    assert repeated_rows("db.orders.aggregate([])", SHOP, "mongodb") is None
