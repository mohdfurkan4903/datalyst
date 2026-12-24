"""A ClickHouse source through the worker, the API and MCP."""

import pytest

from datalyst.catalog.query_tables import catalog_problems, tables_in_sql
from datalyst.config import Settings
from datalyst.core.models import JobStatus, SourceStatus
from datalyst.sync import DataSourceProvider, JobContext, SyncWorker
from tests.integration.test_mcp import call, new_token
from tests.unit.fakes import sql_reply

pytestmark = pytest.mark.integration


@pytest.fixture
def synced(metastore, clickhouse_shop):
    context = JobContext(metastore, DataSourceProvider(Settings(), metastore), 200)
    worker = SyncWorker(context, worker_id="clickhouse-test")
    source = metastore.sources.create(
        "shop-clickhouse",
        "clickhouse",
        clickhouse_shop.url(),
        include_schemas=[clickhouse_shop.name, clickhouse_shop.ops],
    )
    worker.drain()
    with metastore.pool.connection() as conn:
        conn.execute("UPDATE sync_jobs SET run_after = now()")
    worker.drain()
    yield source
    worker.close()


def test_a_clickhouse_source_is_synced_profiled_and_linked(
    metastore, synced, clickhouse_shop
):
    failed = [
        (j.kind, j.error)
        for j in metastore.jobs.recent(synced.id, 100)
        if j.status == JobStatus.FAILED
    ]
    assert failed == []
    assert metastore.sources.get(synced.id).status == SourceStatus.READY
    schema = metastore.catalog.load_schema(synced.id)
    orders = schema.get_table(f"{clickhouse_shop.name}.orders")
    status = next(c for c in orders.columns if c.name == "status")
    assert {v.value for v in status.profile.top_values} == {
        "pending",
        "paid",
        "shipped",
        "cancelled",
    }
    [visits] = [
        r
        for r in metastore.catalog.relationships(synced.id)
        if r["child"].endswith("visits.customer_id")
    ]
    assert visits["parent"].endswith("customers.id")
    assert visits["origin"] == "inferred"


def test_the_names_in_a_query_are_checked(metastore, synced, clickhouse_shop):
    schema = metastore.catalog.load_schema(synced.id)
    shop = clickhouse_shop
    query = (
        f"SELECT o.status, t.target, i.total FROM {shop.name}.orders AS o FINAL "
        "JOIN customers c ON c.id = o.customer_id "
        "JOIN order_items i ON i.order_id = o.id "
        f"JOIN `{shop.ops}`.`Sales Targets` t ON t.country = c.country"
    )
    assert set(tables_in_sql(query, schema, "clickhouse", shop.name)) == {
        f"{shop.name}.orders",
        f"{shop.name}.customers",
        f"{shop.name}.order_items",
        f"{shop.ops}.Sales Targets",
    }
    assert catalog_problems(query, schema, "clickhouse", shop.name) == []
    [problem] = catalog_problems(
        "SELECT nope FROM orders", schema, "clickhouse", shop.name
    )
    assert "nope" in problem


def _add(api, admin, clickhouse_shop):
    url = clickhouse_shop.url().replace(":Datalyst_ro1@", "@")
    created = api.post(
        "/api/sources",
        headers=admin,
        json={
            "name": "clickhouse-shop",
            "connection": {"url": url, "password": "Datalyst_ro1"},
            "include_schemas": [clickhouse_shop.name],
        },
    )
    assert created.status_code == 201, created.text
    return created.json()


def test_asking_a_clickhouse_source(api, admin, analyst, replies, clickhouse_shop):
    source = _add(api, admin, clickhouse_shop)
    assert source["kind"] == "clickhouse"
    replies(
        sql_reply("SELECT COUNT(*) FROM order_lines"),
        sql_reply(
            "SELECT status, COUNT(*) AS n FROM orders GROUP BY status "
            "ORDER BY n DESC LIMIT 10"
        ),
    )
    answer = api.post(
        f"/api/sources/{source['id']}/ask",
        headers=analyst,
        json={"question": "Orders per status?"},
    ).json()

    assert answer["attempts"] == 2, answer
    assert answer["result"]["row_count"] == 4
    assert f"{clickhouse_shop.name}.orders" in answer["tables"]
    system = replies.llm.prompts[0]
    assert "ClickHouse SQL query for a ClickHouse 2" in system
    assert "LIMIT n" in system and "parseDateTimeBestEffortOrNull" in system

    for query in (
        "DELETE FROM orders",
        "SELECT * FROM url('http://x', CSV)",
    ):
        blocked = api.post(
            f"/api/sources/{source['id']}/query", headers=analyst, json={"sql": query}
        )
        assert blocked.status_code == 400

    shown = api.get(f"/api/sources/{source['id']}/connection", headers=admin).json()
    assert shown["kind"] == "clickhouse" and shown["has_password"] is True
    assert "Datalyst_ro1" not in str(shown)


def test_testing_a_connection(api, admin, clickhouse_shop):
    def test(**connection):
        response = api.post(
            "/api/sources/test-connection",
            headers=admin,
            json={"connection": {"url": clickhouse_shop.url(), **connection}},
        )
        return response.status_code, response.text

    assert test()[0] == 200
    for change, message in (
        ({"password": "nope"}, "Login failed"),
        ({"cloud_auth": {"provider": "aws"}, "password": ""}, "not supported"),
        ({"tls": {"mode": "prefer"}}, "another port"),
    ):
        status, text = test(**change)
        assert status == 400 and message in text, text


def test_an_ai_tool_uses_a_clickhouse_source_over_mcp(
    api, admin, analyst, replies, clickhouse_shop
):
    _add(api, admin, clickhouse_shop)
    secret = new_token(api, analyst)["secret"]
    replies(sql_reply("SELECT id FROM orders ORDER BY id LIMIT 3"))

    answer, error = call(
        api, secret, "ask", source="clickhouse-shop", question="First 3 orders?"
    )
    assert error is None and answer["rows_returned"] == 3
    refused, error = call(
        api, secret, "run_sql", source="clickhouse-shop", sql="DROP TABLE orders"
    )
    assert refused is None and error
