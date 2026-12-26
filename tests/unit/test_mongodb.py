"""MongoDB: reading shell queries, refusing unsafe ones, checking fields."""

import uuid
from datetime import UTC, datetime

import pytest
from bson import Binary, Decimal128, Int64, ObjectId, Regex

from datalyst.catalog.query_tables import catalog_problems, referenced_tables
from datalyst.connectors.mongodb import MongoDataSource, parse_query
from datalyst.connectors.mongodb.connection_options import tls_options
from datalyst.connectors.mongodb.documents import (
    at_path,
    documents_as_table,
    plain_value,
    take_documents,
)
from datalyst.connectors.mongodb.fields import (
    query_fields,
    unknown_fields,
    wrong_joins,
    wrong_values,
)
from datalyst.connectors.mongodb.shape import Shape
from datalyst.connectors.mongodb.shell import Reader, ShellError
from datalyst.connectors.mongodb.unique_fields import (
    count_values_pipeline,
    possible_keys,
    uniquely_indexed_fields,
)
from datalyst.core.connection import (
    CloudAuth,
    ConnectionSettings,
    SshTunnel,
    TlsSettings,
    describe,
    merge_secrets,
)
from datalyst.core.exceptions import ConfigurationError, UnsafeQueryError
from datalyst.core.models import Column, ColumnStats, DataSchema, QueryResult, Table
from datalyst.enrichment.profiler import profile_table, type_family

ID = "65a1b2c3d4e5f60718293a4b"
JAN = datetime(2025, 1, 31, tzinfo=UTC)


def value(text: str):
    reader = Reader(text)
    found = reader.value()
    assert reader.at_end()
    return found


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("{a: 1, 'b': [1, 2.5, ], \"$c\": null,}", {"a": 1, "b": [1, 2.5], "$c": None}),
        ("{ // note\n a: /* x */ true }", {"a": True}),
        (r"'it\'s \u00e9\n'", "it's é\n"),
        ("`plain`", "plain"),
        ("-5", -5),
        ("1e3", 1000.0),
        ("0x1F", 31),
        ("60 * 60 * 24", 86400),
        ("(1 + 2) * 3 - 4 / 2", 7.0),
        ('ISODate("2025-01-31")', JAN),
        ('new Date("2025-01-31T00:00:00Z")', JAN),
        ("ISODate('2025-01-31T05:30:00+05:30')", JAN),
        ("new Date(1738281600000)", JAN),
        ("{$date: '2025-01-31T00:00:00Z'}", JAN),
        ("new Date(ISODate('2025-02-01') - 24 * 60 * 60 * 1000)", JAN),
        (f"ObjectId('{ID}')", ObjectId(ID)),
        (f"{{$oid: '{ID}'}}", ObjectId(ID)),
        ("NumberLong('5')", Int64(5)),
        ("NumberDecimal('1.50')", Decimal128("1.50")),
        (f"UUID('{uuid.UUID(int=1)}')", uuid.UUID(int=1)),
        (r"/^a\/b[/]/i", Regex(r"^a/b[/]", "i")),
        ("{a: {$regex: 'x', $options: 'i'}}", {"a": {"$regex": "x", "$options": "i"}}),
        ("{'2025-01': 1}", {"2025-01": 1}),
    ],
)
def test_values_are_read(text, expected):
    assert value(text) == expected


def test_a_date_without_arguments_is_now():
    assert abs((value("new Date()") - datetime.now(UTC)).total_seconds()) < 5
    assert isinstance(value("Date.now()"), int)


@pytest.mark.parametrize(
    "text",
    [
        "function() { return 1 }",
        "() => 1",
        "process",
        "x",
        "require('fs')",
        "`${process.env.HOME}`",
        "{...a}",
        "{[a]: 1}",
        "ObjectId('nope')",
        "ISODate('yesterday')",
        "Date.parse('2025')",
        "1 / 0",
        "'a' + 1",
        "'open",
        "{a: 1",
        "[1 2]",
        "/x/g",
        "NumberDecimal('abc')",
        "new Date(1e300)",
        "[" * 200 + "]" * 200,
        "-" * 5000 + "1",
        "Binary('x', 'y')",
        "@",
    ],
)
def test_anything_but_plain_values_is_refused(text):
    with pytest.raises(ShellError):
        value(text)


@pytest.mark.parametrize(
    ("query", "collection", "pipeline"),
    [
        ("db.orders.aggregate([{$match: {a: 1}}]);", "orders", [{"$match": {"a": 1}}]),
        ("db.orders.aggregate({$count: 'n'})", "orders", [{"$count": "n"}]),
        ("db.orders.aggregate([], {allowDiskUse: true}).toArray()", "orders", []),
        ("db['order lines'].find()", "order lines", []),
        ("db.getCollection('a.b').find({})", "a.b", []),
        ("db.app.events.find()", "app.events", []),
        (
            "db.o.find({a: 1}, {b: 1}).limit(5).skip(2).sort({b: -1})",
            "o",
            [
                {"$match": {"a": 1}},
                {"$sort": {"b": -1}},
                {"$skip": 2},
                {"$limit": 5},
                {"$project": {"b": 1}},
            ],
        ),
        ("db.o.find().limit(0)", "o", []),
        ("db.o.findOne({a: 1})", "o", [{"$match": {"a": 1}}, {"$limit": 1}]),
        ("db.o.countDocuments()", "o", [{"$count": "count"}]),
        ("db.o.find({a: 1}).count()", "o", [{"$match": {"a": 1}}, {"$count": "count"}]),
        (
            "db.o.distinct('a.b', {c: 1})",
            "o",
            [
                {"$match": {"c": 1}},
                {"$unwind": "$a"},
                {"$unwind": "$a.b"},
                {"$group": {"_id": "$a.b"}},
                {"$sort": {"_id": 1}},
                {"$project": {"_id": 0, "a_b": "$_id"}},
            ],
        ),
    ],
)
def test_queries_become_pipelines(query, collection, pipeline):
    parsed = parse_query(query)
    assert (parsed.collection, parsed.pipeline) == (collection, pipeline)


@pytest.mark.parametrize(
    "query",
    [
        "",
        "SELECT 1",
        "db",
        "db.orders",
        "db.orders.aggregate()",
        "db.orders.aggregate('x')",
        "db.orders.aggregate([{$match: {}, $limit: 1}])",
        "db.orders.aggregate([]) db.orders.drop()",
        "db.orders.aggregate([]); db.orders.drop()",
        "db.orders.aggregate([]).forEach(1)",
        "db.orders.find().explain('x')",
        "db.orders.countDocuments().sort({a: 1})",
        "db.orders.insertOne({a: 1})",
        "db.orders.deleteMany({})",
        "db.orders.updateMany({}, {$set: {a: 1}})",
        "db.orders.findOneAndDelete({})",
        "db.orders.mapReduce('a', 'b')",
        "db.orders.drop()",
        "db.dropDatabase()",
        "db.runCommand({ping: 1})",
        "db.adminCommand({shutdown: 1})",
        "db.system.users.find()",
        "db.getCollection('system.profile').find()",
        "db.orders.aggregate([{$out: 'x'}])",
        "db.orders.aggregate([{$merge: {into: 'x'}}])",
        "db.orders.aggregate([{'$out': {db: 'x', coll: 'y'}}])",
        "db.orders.aggregate([{'\\u0024out': 'x'}])",
        "db.orders.aggregate([{$facet: {a: [{$out: 'x'}]}}])",
        "db.orders.aggregate([{$lookup: {from: 'c', pipeline: [{$merge: 'x'}], as: 'c'}}])",
        "db.orders.aggregate([{$unionWith: {coll: 'c', pipeline: [{$out: 'x'}]}}])",
        "db.orders.aggregate([{$lookup: {from: {db: 'x', coll: 'y'}, as: 'c'}}])",
        "db.orders.aggregate([{$unionWith: 'system.users'}])",
        "db.orders.aggregate([{$graphLookup: {from: 'system.users', as: 'x'}}])",
        "db.orders.find({$where: 'sleep(1000)'})",
        "db.orders.find({$or: [{a: 1}, {$where: '1'}]})",
        "db.orders.aggregate([{$match: {$expr: {$function: {body: 'x'}}}}])",
        "db.orders.aggregate([{$group: {_id: 1, x: {$accumulator: {init: 'x'}}}}])",
        "db.orders.aggregate([{$currentOp: {}}])",
        "db.orders.aggregate([{$collStats: {}}])",
        "db.orders.aggregate([{$documents: []}])",
        "db.getSiblingDB(1).a.find()",
        "db.orders.find(1)",
    ],
)
def test_unsafe_or_unreadable_queries_are_refused(query):
    with pytest.raises(UnsafeQueryError):
        parse_query(query)


def test_every_collection_read_is_known_for_access_rules():
    query = (
        "db.orders.aggregate([{$lookup: {from: 'customers', as: 'c', pipeline: ["
        "{$unionWith: {coll: 'old', pipeline: [{$lookup: {from: 'deep', as: 'd'}}]}}]}},"
        "{$facet: {x: [{$unionWith: 'secret'}]}},"
        "{$graphLookup: {from: 'staff', startWith: '$a', connectFromField: 'a',"
        " connectToField: 'b', as: 's'}}])"
    )
    names = {"orders", "customers", "old", "deep", "secret", "staff"}
    assert {name for _, name in referenced_tables(query, "mongodb")} == names
    other = "db.getSiblingDB('hr').pay.find()"
    assert referenced_tables(other, "mongodb") == [("hr", "pay")]

    columns = [Column(name="_id", data_type="int")]
    schema = DataSchema(
        tables=[
            Table(schema_name="shop", name=name, columns=columns)
            for name in names - {"secret"}
        ]
    )
    [problem] = catalog_problems(query, schema, "mongodb", "shop")
    assert "secret" in problem
    assert "hr.pay" in catalog_problems(other, schema, "mongodb", "shop")[0]


FIELDS = {
    "orders": {
        "_id": "objectId",
        "status": "string",
        "orderedAt": "date",
        "customer": "string",
        "items": "array<object>",
        "items.qty": "int in items[]",
        "days": "object",
    },
    "customers": {
        "_id": "objectId",
        "address": "object",
        "address.city": "string",
    },
}


def _unknown(query: str) -> list[str]:
    parsed = parse_query(query)
    return unknown_fields(parsed, query_fields(parsed, FIELDS))


JOIN = "{$lookup: {from: 'customers', localField: '_id', foreignField: '_id', as: 'c'}}"


@pytest.mark.parametrize(
    ("query", "missing"),
    [
        ("db.orders.find({stats: 'x', status: 'y'})", ["stats"]),
        ("db.orders.find({$or: [{a: 1}, {$expr: {$gt: ['$b', 1]}}]})", ["a", "b"]),
        ("db.orders.find({a: {$exists: false}})", []),
        ("db.orders.aggregate([{$group: {_id: '$x', n: {$sum: '$items.price'}}}])", None),
        (("db.orders.aggregate([{$group: {_id: '$status', n: {$sum: 1}}},"
         "{$sort: {n: -1}}, {$project: {_id: 0, s: '$_id', n: 1}}])"), []),
        ("db.orders.find({'items.0.qty': 1})", []),
        ("db.orders.find({'days.2025-01-01': 1})", []),
        (f"db.orders.aggregate([{JOIN}, {{$match: {{'c.address.city': 'x'}}}}])", []),
        (f"db.orders.aggregate([{JOIN}, {{$match: {{'c.city': 'x'}}}}])", ["c.city"]),
        ((f"db.orders.aggregate([{JOIN}, {{$unwind: '$c'}},"
         " {$group: {_id: '$c.name'}}])"), ["c.name"]),
        ("db.orders.aggregate([{$project: {x: {$literal: '$nope'}}}])", []),
        ("db.orders.aggregate([{$project: {x: '$$ROOT.nope'}}])", ["nope"]),
        (("db.orders.aggregate([{$unwind: '$items'}, {$replaceRoot: "
         "{newRoot: '$items'}}, {$match: {qty: 1}}])"), []),
    ],
)  # fmt: skip
def test_misspelled_fields_are_found(query, missing):
    assert _unknown(query) == (["x", "items.price"] if missing is None else missing)


@pytest.mark.parametrize(
    ("query", "hint"),
    [
        ("db.orders.find({orderedAt: {$gte: '2025-01-01'}})", 'ISODate("2025-01-01")'),
        ("db.orders.find({orderedAt: {$not: {$lt: 5}}})", "ISODate"),
        (f"db.orders.find({{_id: '{ID}'}})", "ObjectId"),
        ("db.orders.find({status: {$in: [1, 2]}})", "in quotes"),
        ("db.orders.find({'items.qty': '1'})", "a number"),
        ("db.orders.aggregate([{$match: {$expr: {$eq: ['$orderedAt', '2025-01-01']}}}])",
         "ISODate"),
        (("db.orders.aggregate([{$project: {y: {$cond: [{$gt: ['2025', '$orderedAt']},"
         "1, 0]}}}])"), "ISODate"),
        ("db.orders.find({orderedAt: {$gte: ISODate('2025-01-01')}, status: 'x'})", None),
        (("db.orders.aggregate([{$set: {orderedAt: {$dateToString: {date: '$orderedAt'}}}}"
         ", {$match: {orderedAt: '2025'}}])"), None),
        ("db.orders.find({status: /x/, orderedAt: null})", None),
    ],
)  # fmt: skip
def test_values_of_the_wrong_type_are_found(query, hint):
    parsed = parse_query(query)
    found = wrong_values(parsed, query_fields(parsed, FIELDS))
    assert (hint in found[0]) if hint else (found == [])


def test_joining_an_id_with_a_text_is_found():
    def problems(local: str) -> list[str]:
        query = parse_query(
            f"db.orders.aggregate([{{$lookup: {{from: 'customers', localField: "
            f"'{local}', foreignField: '_id', as: 'c'}}}}])"
        )
        return wrong_joins(query, FIELDS)

    assert "$toObjectId" in problems("customer")[0]
    assert problems("_id") == []


@pytest.mark.parametrize(
    "stage",
    [
        "{$set: {pipeline: [1, 2]}}",
        "{$addFields: 5}",
        "{$project: 'status'}",
        "{$bucket: null}",
        "{$bucket: {groupBy: '$status', output: ['n']}}",
        "{$geoNear: 5}",
    ],
)
def test_malformed_stages_are_left_to_the_server(stage):
    query = f"db.orders.aggregate([{stage}])"
    assert _unknown(query) == []
    assert wrong_joins(parse_query(query), FIELDS) == []


def test_objects_inside_a_lookup_table_go_with_it():
    documents = [{"sales": {f"day{i}": {"n": i, "by": {"x": 1}}}} for i in range(60)]
    assert Shape.of(documents).types() == {"sales": "object"}


def test_fields_are_worked_out_from_documents():
    documents = [
        {
            "_id": i,
            "price": [1, 2.5][i % 2],
            "address": {"city": "Pune"},
            "items": [{"sku": "a"}, {"sku": "b", "qty": Int64(1)}],
            "tags": [["x"], []][i % 2],
            "days": {f"d{i}-{j}": 1 for j in range(3)},
            "mixed": ["a", 1][i % 2],
            "none": None,
            "$odd": 1,
            "dotted.name": 1,
        }
        for i in range(60)
    ]
    documents[0]["rare"] = True
    shape = Shape.of(documents)
    assert shape.types() == {
        "_id": "int",
        "price": "double",
        "address": "object",
        "address.city": "string",
        "items": "array<object>",
        "items.sku": "string in items[]",
        "items.qty": "long in items[]",
        "tags": "array<string>",
        "days": "object",  # keyed by day, not fields
        "mixed": "string | int",
        "none": "null",
        "rare": "bool",
    }
    assert at_path(documents[1], "items.qty") == 1
    assert at_path(documents[1], "address.nope") is None


@pytest.mark.parametrize(
    ("values", "expected"),
    [
        (["a", 1], "string | int"),
        ([1, "a"], "string | int"),
        ([1, "a", 2], "int | string"),
        ([True, "a"], "bool | string"),
        (["a", True], "bool | string"),
    ],
)
def test_the_order_of_types_does_not_depend_on_the_documents(values, expected):
    assert Shape.of({"x": value} for value in values).types() == {"x": expected}


def test_rows_from_documents():
    columns, rows = documents_as_table(
        [
            {"_id": {"a": 1, "b": 2}, "n": 5},
            {"_id": {"a": 1}, "n": Decimal128("1.5"), "x": [ObjectId(ID)]},
        ]
    )
    assert columns == ["a", "b", "n", "x"]
    assert rows[0] == [1, 2, 5, None]
    assert str(rows[1][2]) == "1.5" and rows[1][3] == [ID]
    # Not opened up when a name would be lost.
    assert documents_as_table([{"_id": {"n": 1}, "n": 2}])[0] == ["_id", "n"]
    assert plain_value(Binary(uuid.UUID(int=1).bytes, 4)) == str(uuid.UUID(int=1))


def _options(url="mongodb://u:p@h/db", **parts):
    return tls_options(ConnectionSettings(url=url, **parts))


def test_encryption_options():
    from tests.certs import make_ca

    ca = make_ca()
    pair = {"client_cert": ca.client.cert, "client_key": ca.client.key}
    assert _options() == {}
    assert _options(tls=TlsSettings(mode="disable")) == {"tls": False}
    assert _options(tls=TlsSettings(mode="require")) == {
        "tls": True,
        "tlsAllowInvalidCertificates": True,
    }
    assert _options(tls=TlsSettings(mode="verify-ca")) == {
        "tls": True,
        "tlsAllowInvalidHostnames": True,
    }
    assert _options(tls=TlsSettings(ca_cert=ca.ca.cert)) == {"tls": True}
    assert _options(tls=TlsSettings(**pair)) == {"tls": True}  # the password signs in
    x509 = _options("mongodb://h/db", tls=TlsSettings(**pair))
    assert x509["authMechanism"] == "MONGODB-X509" and x509["tls"] is True


def test_cloud_sign_in():
    aws = CloudAuth(provider="aws")
    options = _options("mongodb+srv://h/db", cloud_auth=aws)
    assert options["authMechanism"] == "MONGODB-AWS" and options["tls"] is True
    for url, auth, message in (
        ("mongodb://u:p@h/db", aws, "no password"),
        ("mongodb://h/db", CloudAuth(provider="azure"), "MONGODB-OIDC"),
    ):
        with pytest.raises(ConfigurationError, match=message):
            _options(url, cloud_auth=auth)


@pytest.mark.parametrize(
    ("url", "message"),
    [
        ("mongodb://h", "Give the database"),
        ("mongodb://h/admin", "own database"),
        ("mongodb://h/config", "own database"),
    ],
)
def test_addresses_that_cannot_work(url, message):
    with pytest.raises(ConfigurationError, match=message):
        MongoDataSource(url)
    with pytest.raises(ConfigurationError, match="own database"):
        MongoDataSource("mongodb://h/db", include_schemas=["local"])


def test_a_tunnel_needs_one_server():
    ssh = SshTunnel(host="b", user="u", password="p")
    for url in ("mongodb+srv://h/db", "mongodb://a:1,b:2/db"):
        with pytest.raises(ConfigurationError, match="single host"):
            MongoDataSource(ConnectionSettings(url=url, ssh=ssh))


def test_addresses_with_several_hosts_are_shown_and_edited():
    url = "mongodb://u:s3cret@a:1,b:2/db?tlsCertificateKeyFilePassword=hush"
    old = ConnectionSettings(url=url)
    shown = describe(old)
    assert shown["host"] == "a:1,b:2" and shown["port"] is None
    assert "s3cret" not in str(shown) and "hush" not in str(shown)
    edited = merge_secrets({"url": "mongodb://u@b:2,a:1/shop"}, old)
    assert edited.url == "mongodb://u:s3cret@b:2,a:1/shop"
    with pytest.raises(ValueError, match="Enter the password again"):
        merge_secrets({"url": "mongodb://u@a:1,c:3/db"}, old)
    srv = ConnectionSettings(url="mongodb+srv://u:p@h/db")
    assert describe(srv)["srv"] is True and describe(srv)["kind"] == "mongodb"


def test_documents_with_different_fields_stay_apart_when_limited():
    found = iter([{"a": 1}, {"b": 2, "a": 3}, {"c": 4}])
    documents, taken = take_documents(found, 2)
    assert documents == [{"a": 1}, {"b": 2, "a": 3}] and taken.more
    documents, taken = take_documents(iter([{}, {"a": 1}]), 5)
    assert documents == [{}, {"a": 1}] and not taken.more


def test_unique_indexes_on_one_field_say_which_fields_are_unique():
    indexes = [
        {"key": {"_id": 1}, "name": "_id_"},
        {"key": {"ord_id": 1}, "name": "a", "unique": True},
        {"key": {"code": -1}, "name": "b", "unique": True},
        {"key": {"cust_id": 1, "ord_dt": 1}, "name": "c", "unique": True},
        {"key": {"email": 1}, "name": "d", "unique": True, "sparse": True},
        {
            "key": {"sku": 1},
            "name": "e",
            "unique": True,
            "partialFilterExpression": {"active": True},
        },
        {"key": {"region": 1}, "name": "f"},
        {"key": {"tag": "hashed"}, "name": "g"},
    ]
    assert uniquely_indexed_fields(indexes) == {"ord_id", "code"}
    assert uniquely_indexed_fields([]) == set()


def test_only_fields_that_could_be_keys_are_counted():
    table = Table(
        schema_name="erp",
        name="ord_hdr",
        primary_key=["_id"],
        columns=[
            Column(name=name, data_type=kind)
            for name, kind in [
                ("_id", "objectId"),
                ("ord_id", "int"),
                ("ord_no", "string"),
                ("cust.ref", "long"),
                ("items.sku", "string in items[]"),
                ("tags", "array<string>"),
                ("tot_amt", "decimal"),
                ("ord_dt", "date"),
                ("mixed", "int | string"),
            ]
        ],
    )
    keys = ("integer", "text", "uuid")
    assert possible_keys(table, lambda kind: type_family(kind) in keys) == [
        "ord_id",
        "ord_no",
        "cust.ref",
        "mixed",
    ]


def test_distinct_values_are_counted_with_missing_ones_apart():
    first, second = count_values_pipeline("cust.ref")
    assert first == {"$group": {"_id": "$cust.ref", "n": {"$sum": 1}}}
    assert set(second["$group"]) == {"_id", "values", "nulls", "total"}


def test_counted_fields_of_a_big_collection_are_unique_keys():
    """With 500 sampled documents of 6,000, only the counts can tell."""
    table = Table(
        schema_name="erp",
        name="ord_hdr",
        row_estimate=6000,
        primary_key=["_id"],
        columns=[
            Column(name="_id", data_type="objectId"),
            Column(name="ord_id", data_type="int"),
            Column(name="cust_id", data_type="int"),
        ],
    )
    sample = QueryResult(
        columns=["_id", "ord_id", "cust_id"],
        rows=[[str(i), i, i % 900] for i in range(500)],
        row_count=500,
    )
    unknown = profile_table(table, [], sample)
    assert not unknown["ord_id"].unique
    stats = [
        ColumnStats(column="ord_id", distinct=6000.0, null_fraction=0.0),
        ColumnStats(column="cust_id", distinct=900.0, null_fraction=0.0),
    ]
    counted = profile_table(table, stats, sample)
    assert counted["ord_id"].unique
    assert not counted["cust_id"].unique
