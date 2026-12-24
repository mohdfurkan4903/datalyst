"""A MongoDB source through the worker, the API and MCP."""

import pytest

from datalyst.catalog.query_tables import catalog_problems, tables_in_sql
from datalyst.config import Settings
from datalyst.core.models import JobStatus, SourceStatus
from datalyst.sync import DataSourceProvider, JobContext, SyncWorker
from tests.integration.test_mcp import call, new_token
from tests.unit.fakes import sql_reply

pytestmark = pytest.mark.integration


@pytest.fixture
def synced(metastore, mongodb_shop):
    context = JobContext(metastore, DataSourceProvider(Settings(), metastore), 200)
    worker = SyncWorker(context, worker_id="mongodb-test")
    source = metastore.sources.create(
        "shop-mongodb",
        "mongodb",
        mongodb_shop.url(),
        include_schemas=[mongodb_shop.name, mongodb_shop.ops],
    )
    worker.drain()
    with metastore.pool.connection() as conn:
        conn.execute("UPDATE sync_jobs SET run_after = now()")
    worker.drain()
    yield source
    worker.close()


def test_a_mongodb_source_is_synced_profiled_and_linked(
    metastore, synced, mongodb_shop
):
    failed = [
        (j.kind, j.error)
        for j in metastore.jobs.recent(synced.id, 100)
        if j.status == JobStatus.FAILED
    ]
    assert failed == []
    assert metastore.sources.get(synced.id).status == SourceStatus.READY
    schema = metastore.catalog.load_schema(synced.id)
    orders = schema.get_table(f"{mongodb_shop.name}.orders")
    status = next(c for c in orders.columns if c.name == "status")
    assert {v.value for v in status.profile.top_values} == {
        "pending",
        "paid",
        "shipped",
        "cancelled",
    }
    [link] = [
        r
        for r in metastore.catalog.relationships(synced.id)
        if r["child"].endswith("orders.customer_id")
    ]
    assert link["parent"].endswith("customers._id")
    assert link["origin"] == "inferred"


def test_the_names_in_a_query_are_checked(metastore, synced, mongodb_shop):
    schema = metastore.catalog.load_schema(synced.id)
    shop = mongodb_shop
    query = (
        "db.orders.aggregate([{$lookup: {from: 'customers', localField: "
        "'customer_id', foreignField: '_id', as: 'c'}}])"
    )
    assert set(tables_in_sql(query, schema, "mongodb", shop.name)) == {
        f"{shop.name}.orders",
        f"{shop.name}.customers",
    }
    dotted = f"db.getSiblingDB('{shop.ops}').app.events.find()"
    assert tables_in_sql(dotted, schema, "mongodb", shop.name) == [
        f"{shop.ops}.app.events"
    ]
    assert catalog_problems(query, schema, "mongodb", shop.name) == []
    [problem] = catalog_problems("db.ordrs.find()", schema, "mongodb", shop.name)
    assert "ordrs" in problem


def _add(api, admin, mongodb_shop):
    url = mongodb_shop.url().replace(":Datalyst_ro1@", "@")
    created = api.post(
        "/api/sources",
        headers=admin,
        json={
            "name": "mongodb-shop",
            "connection": {"url": url, "password": "Datalyst_ro1"},
            "include_schemas": [mongodb_shop.name],
        },
    )
    assert created.status_code == 201, created.text
    return created.json()


def test_asking_a_mongodb_source(api, admin, analyst, replies, mongodb_shop):
    source = _add(api, admin, mongodb_shop)
    assert source["kind"] == "mongodb"
    replies(
        sql_reply("db.order_lines.countDocuments()"),
        sql_reply(
            "db.orders.aggregate([{$group: {_id: '$status', n: {$sum: 1}}}, "
            "{$project: {_id: 0, status: '$_id', n: 1}}])"
        ),
    )
    answer = api.post(
        f"/api/sources/{source['id']}/ask",
        headers=analyst,
        json={"question": "Orders per status?"},
    ).json()

    assert answer["attempts"] == 2, answer
    assert answer["result"]["row_count"] == 4
    assert f"{mongodb_shop.name}.orders" in answer["tables"]
    system = replies.llm.prompts[0]
    assert "one MongoDB query for a MongoDB " in system
    assert "db.orders.aggregate" in system and "```javascript" in system
    assert "SELECT" not in system

    for query in (
        "db.orders.deleteMany({})",
        "db.orders.aggregate([{$out: 'copy'}])",
    ):
        blocked = api.post(
            f"/api/sources/{source['id']}/query", headers=analyst, json={"sql": query}
        )
        assert blocked.status_code == 400

    shown = api.get(f"/api/sources/{source['id']}/connection", headers=admin).json()
    assert shown["kind"] == "mongodb" and shown["has_password"] is True
    assert "Datalyst_ro1" not in str(shown)


def test_testing_a_connection(api, admin, mongodb_shop):
    def test(**connection):
        response = api.post(
            "/api/sources/test-connection",
            headers=admin,
            json={"connection": {"url": mongodb_shop.url(), **connection}},
        )
        return response.status_code, response.text

    assert test()[0] == 200
    for change, message in (
        ({"password": "nope"}, "Login failed"),
        ({"cloud_auth": {"provider": "azure"}, "password": ""}, "MONGODB-OIDC"),
        ({"tls": {"mode": "prefer"}}, "choose disable"),
    ):
        status, text = test(**change)
        assert status == 400 and message in text, text


def test_an_ai_tool_uses_a_mongodb_source_over_mcp(
    api, admin, analyst, replies, mongodb_shop
):
    _add(api, admin, mongodb_shop)
    secret = new_token(api, analyst)["secret"]
    replies(sql_reply("db.orders.find().sort({_id: 1}).limit(3)"))

    answer, error = call(
        api, secret, "ask", source="mongodb-shop", question="First 3 orders?"
    )
    assert error is None and answer["rows_returned"] == 3
    refused, error = call(
        api, secret, "run_sql", source="mongodb-shop", sql="db.orders.drop()"
    )
    assert refused is None and error
