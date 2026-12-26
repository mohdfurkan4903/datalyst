"""The MongoDB connector against a real server."""

import threading
import time
from datetime import datetime

import pytest
from bson.datetime_ms import DatetimeMS
from pymongo.errors import OperationFailure

from datalyst.connectors.mongodb import MongoDataSource, statistics
from datalyst.core.exceptions import QueryExecutionError
from datalyst.core.models import ColumnRef, DataSchema, TableKind, TableRef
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


def test_a_date_after_the_year_9999_stops_nothing(mongodb_shop):
    """Such as one that a program multiplied by 1000 twice."""
    db = mongodb_shop.admin[mongodb_shop.name]
    late, usual = DatetimeMS(1_700_000_000_000_000), datetime(2026, 1, 5)
    db.late.insert_many([{"_id": 1, "at": usual}, {"_id": 2, "at": late}])
    try:
        with MongoDataSource(mongodb_shop.url()) as source:
            [table] = [t for t in source.get_schema().tables if t.name == "late"]
            assert {c.name: c.data_type for c in table.columns}["at"] == "date"
            result = source.execute("db.late.find({}).sort({_id: 1})")
            assert [row[1] for row in result.rows] == [
                usual,
                "1700000000000000 ms after 1970",
            ]
            source.sample_rows(table.ref)
            profile(source, table)
    finally:
        db.late.drop()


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


def test_keys_of_big_collections_are_found(mongodb_shop, monkeypatch):
    """500 sampled documents can't show that a field of a bigger collection is
    unique, and links to it went unfound. A unique index or a count shows it."""
    name = mongodb_shop.name
    db = mongodb_shop.admin[name]
    db.ord_hdr.insert_many(
        {"ord_id": i, "cust_ref": i % 300, "note": None if i % 2 else "x"}
        for i in range(1, 3001)
    )
    db.shp_trk.insert_many({"trk_no": f"T{i:05}", "ord_id": i} for i in range(1, 2501))
    db.shp_trk.create_index("trk_no", unique=True)
    db.pmt_txn.insert_many(
        {"pmt_id": i, "ord_id": 1 + i % 3000, "trk_no": f"T{1 + i % 2500:05}"}
        for i in range(4000)
    )
    try:
        with MongoDataSource(mongodb_shop.url()) as source:

            def stats(collection: str) -> dict:
                ref = TableRef(schema_name=name, name=collection)
                return {s.column: s for s in source.column_stats(ref)}

            orders = stats("ord_hdr")
            assert (orders["ord_id"].distinct, orders["ord_id"].null_fraction) == (
                3000,
                0,
            )
            assert orders["cust_ref"].distinct == 300
            assert (orders["note"].distinct, orders["note"].null_fraction) == (1, 0.5)
            assert stats("shp_trk")["trk_no"].distinct == 2500
            assert stats("paid_orders") == {}  # a view
            assert stats("empty") == {}

            refs = [
                TableRef(schema_name=name, name=n)
                for n in ("ord_hdr", "shp_trk", "pmt_txn")
            ]
            schema = DataSchema(tables=source.describe_tables(refs))
            for table in schema.tables:
                profiles = profile(source, table).profiles
                table.columns = [
                    c.model_copy(update={"profile": profiles[c.name]})
                    for c in table.columns
                ]
            found = {
                (r.child.qualified_name, r.parent.qualified_name)
                for r in relationships(source, schema)
            }
            assert {
                (f"{name}.pmt_txn.ord_id", f"{name}.ord_hdr.ord_id"),
                (f"{name}.shp_trk.ord_id", f"{name}.ord_hdr.ord_id"),
                (f"{name}.pmt_txn.trk_no", f"{name}.shp_trk.trk_no"),
            } <= found

            # Too big to count: only the unique index is read.
            monkeypatch.setattr(statistics, "STATS_MAX_DOCUMENTS", 1000)
            assert stats("ord_hdr") == {}
            assert stats("shp_trk")["trk_no"].distinct == 2500
    finally:
        for collection in ("ord_hdr", "shp_trk", "pmt_txn"):
            db.drop_collection(collection)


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
    client = mongodb_source._connection.client()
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


def test_objects_keyed_by_value_can_hold_objects(mongodb_source, mongodb_shop):
    db = mongodb_shop.admin[mongodb_shop.name]
    db.keyed.insert_one({"sales": {f"day{i}": {"n": i} for i in range(60)}})
    db.keyed.insert_many({"sales": {f"day{i}": {"n": i}}} for i in range(60, 90))
    try:
        table = TableRef(schema_name=mongodb_shop.name, name="keyed")
        [described] = mongodb_source.describe_tables([table])
        assert [column.name for column in described.columns] == ["_id", "sales"]
    finally:
        db.keyed.drop()


def test_a_malformed_stage_gets_the_answer_of_the_server(mongodb_source):
    with pytest.raises(QueryExecutionError, match="specification must be an object"):
        mongodb_source.execute("db.orders.aggregate([{$project: 5}])")
