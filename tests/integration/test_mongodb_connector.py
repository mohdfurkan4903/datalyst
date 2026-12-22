"""The MongoDB connector against a real server."""

import threading
import time

import pytest
from pymongo.errors import OperationFailure

from datalyst.connectors.mongodb import MongoDataSource
from datalyst.core.exceptions import QueryExecutionError
from datalyst.core.models import ColumnRef, TableKind, TableRef
from datalyst.enrichment.pipeline import profile, relationships
from tests.integration.mongodb_shop import SKIPPED

pytestmark = pytest.mark.integration


def test_the_structure_is_read(mongodb_source, mongodb_shop):
    tables = {t.qualified_name: t for t in mongodb_source.get_schema().tables}
    name, ops = mongodb_shop.name, mongodb_shop.ops
    assert set(tables) == {
        *(f"{name}.{t}" for t in ("customers", "products", "orders", "visits")),
        *(f"{name}.{t}" for t in ("paid_orders", "empty")),
        f"{ops}.Sales Targets",
        f"{ops}.app.events",
    }
    customers = tables[f"{name}.customers"]
    assert customers.description == "People who can order."
    assert customers.row_estimate == 60 and customers.primary_key == ["_id"]
    columns = {c.name: c for c in customers.columns}
    assert columns["tier"].description == "Loyalty level"
    assert columns["address.city"].data_type == "string"
    assert columns["referredBy"].data_type == "objectId"  # only declared
    orders = {c.name: c for c in tables[f"{name}.orders"].columns}
    assert orders["items.qty"].data_type == "int in items[]"
    assert orders["coupon"].nullable and not orders["status"].nullable
    assert tables[f"{name}.paid_orders"].kind == TableKind.VIEW
    assert tables[f"{name}.empty"].columns == []
    events = {c.name: c.data_type for c in tables[f"{ops}.app.events"].columns}
    assert events["counts"] == "object" and "counts.day-0-0" not in events
    assert events["kind"] == "string | int" and events["uid"] == "uuid"


def test_changes_are_noticed_and_nothing_else(mongodb_shop):
    db = mongodb_shop.admin[mongodb_shop.name]
    db.changing.insert_many({"a": i} for i in range(50))
    try:
        with MongoDataSource(mongodb_shop.url()) as source:

            def prints() -> dict:
                return {f.table.name: f.fingerprint for f in source.fingerprints()}

            before = prints()
            db.changing.insert_one({"a": 51, "once": 1})  # a rare field, one more row
            assert prints() == before
            db.changing.update_many({}, {"$set": {"b": "x"}})
            after = prints()
            assert after.pop("changing") != before.pop("changing")
            assert after == before
    finally:
        db.changing.drop()


def _rows(source, query):
    return source.execute(source.validate(query)).rows


def test_queries(mongodb_source, mongodb_shop):
    ask = mongodb_source
    assert _rows(ask, "db.orders.countDocuments({status: 'paid'})") == [[150]]
    assert _rows(ask, "db.orders.countDocuments({status: 'nope'})") == [[0]]
    assert _rows(ask, "db.orders.distinct('items.qty')") == [[1], [2]]
    assert _rows(ask, "db.paid_orders.countDocuments()") == [[150]]
    assert _rows(ask, "db.empty.find()") == []
    without = _rows(
        ask,
        "db.customers.aggregate([{$lookup: {from: 'orders', localField: '_id', "
        "foreignField: 'customer_id', as: 'o'}}, {$match: {o: []}}, {$count: 'n'}])",
    )
    assert without == [[SKIPPED]]
    result = ask.execute(
        "db.orders.aggregate([{$unwind: '$items'}, {$group: {_id: {s: '$status'}, "
        "total: {$sum: {$multiply: ['$items.qty', '$items.price']}}}}, "
        "{$sort: {_id: 1}}])"
    )
    assert result.columns == ["s", "total"]
    assert result.rows[0] == ["cancelled", 2250.0]
    other = (
        f"db.getSiblingDB('{mongodb_shop.ops}')['Sales Targets'].find({{_id: 'Köln'}})"
    )
    assert _rows(ask, other) == [["Köln", 2000]]
    capped = ask.execute("db.orders.find()")
    assert capped.row_count == 50 and capped.truncated
    capped.model_dump_json()
    ask.execute(
        f"db.getSiblingDB('{mongodb_shop.ops}').app.events.find()"
    ).model_dump_json()


@pytest.mark.parametrize(
    ("query", "message"),
    [
        ("db.orders.find({stats: 1})", 'column "stats" does not exist.*status'),
        ("db.nope.find()", 'relation "nope" does not exist'),
        ("db.orders.find({orderedAt: {$gt: '2025-02-01'}})", "ISODate"),
        ("db.getSiblingDB('admin').users.find()", "not connected"),
        (
            (
                "db.visits.aggregate([{$lookup: {from: 'customers', localField: "
                "'customer', foreignField: '_id', as: 'c'}}])"
            ),
            r"\$toObjectId",
        ),
        ("db.orders.aggregate([{$group: {n: {$sum: 1}}}])", "_id"),
    ],
)
def test_mistakes_are_explained(mongodb_source, query, message):
    with pytest.raises(QueryExecutionError, match=message):
        mongodb_source.execute(query)


def test_a_rare_field_is_not_called_missing(mongodb_source):
    found = {
        c.name
        for c in mongodb_source.describe_tables(
            [t.ref for t in mongodb_source.get_schema().tables if t.name == "orders"]
        )[0].columns
    }
    assert "giftNote" not in found
    [[count]] = _rows(mongodb_source, "db.orders.find({giftNote: /birthday/}).count()")
    assert count == 1


def test_profiling(mongodb_source, mongodb_shop):
    name = mongodb_shop.name
    tables = {t.name: t for t in mongodb_source.get_schema().tables}
    orders = profile(mongodb_source, tables["orders"]).profiles
    assert {v.value for v in orders["status"].top_values} == {
        "pending", "paid", "shipped", "cancelled",
    }  # fmt: skip
    ref = TableRef(schema_name=name, name="orders")
    qty = mongodb_source.top_values(ColumnRef(table=ref, column="items.qty"))
    assert [(v.value, v.count) for v in qty] == [("1", 600), ("2", 600)]
    assert mongodb_source.sample_rows(ref, 5).row_count == 5

    schema = mongodb_source.get_schema()
    for table in schema.tables:
        if table.columns:
            table.columns = [
                c.model_copy(
                    update={"profile": profile(mongodb_source, table).profiles[c.name]}
                )
                for c in table.columns
            ]
    found = {
        (r.child.qualified_name, r.parent.qualified_name)
        for r in relationships(mongodb_source, schema)
    }
    assert (f"{name}.orders.customer_id", f"{name}.customers._id") in found
    assert (f"{name}.orders.items.product_id", f"{name}.products._id") in found


def test_a_slow_query_is_stopped(mongodb_shop):
    with MongoDataSource(mongodb_shop.url(), timeout_seconds=1) as source:
        started = time.monotonic()
        with pytest.raises(QueryExecutionError, match="maximum execution time"):
            source.execute(
                "db.orders.aggregate([{$lookup: {from: 'orders', let: {a: '$status'}, "
                "pipeline: [{$lookup: {from: 'orders', let: {b: '$status'}, pipeline: ["
                "{$match: {$expr: {$ne: ['$status', {$concat: ['$$a', '$$b']}]}}}, "
                "{$count: 'n'}], as: 'y'}}, {$count: 'n'}], as: 'x'}}, {$count: 'n'}])"
            )
        assert time.monotonic() - started < 5
        assert _rows(source, "db.products.countDocuments()") == [[20]]


def test_many_questions_at_once(mongodb_source):
    results: list = []

    def ask() -> None:
        results.append(_rows(mongodb_source, "db.orders.countDocuments()"))

    threads = [threading.Thread(target=ask) for _ in range(20)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert results == [[[600]]] * 20


def test_the_reader_cannot_write(mongodb_source, mongodb_shop):
    client = mongodb_source._connected()
    with pytest.raises(OperationFailure):
        client[mongodb_shop.name].orders.insert_one({"a": 1})


def test_connection_problems_are_explained(mongodb_shop):
    good = mongodb_shop.url()
    for url, message in (
        (mongodb_shop.url(password="nope"), "Login failed"),
        (good.split("?")[0] + "?authSource=admin", "Login failed"),
        (mongodb_shop.url(database="nowhere"), "may not read that"),
        (good.replace(mongodb_shop.address, "127.0.0.1:1"), "Could not connect"),
        (good.replace(mongodb_shop.address, "no.such.invalid"), "Could not find"),
    ):
        with (
            MongoDataSource(url, connect_timeout_seconds=1) as source,
            pytest.raises(QueryExecutionError, match=message),
        ):
            source.check()
