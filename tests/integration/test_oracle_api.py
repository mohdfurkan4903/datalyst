"""An Oracle source through the worker, the API and MCP."""

import pytest

from datalyst.catalog.query_tables import catalog_problems, tables_in_sql
from datalyst.config import Settings
from datalyst.core.models import JobStatus, SourceStatus
from datalyst.sync import DataSourceProvider, JobContext, SyncWorker
from tests.integration.test_mcp import call, new_token
from tests.unit.fakes import sql_reply

pytestmark = pytest.mark.integration


@pytest.fixture
def synced(metastore, oracle_shop):
    context = JobContext(metastore, DataSourceProvider(Settings(), metastore), 200)
    worker = SyncWorker(context, worker_id="oracle-test")
    source = metastore.sources.create(
        "shop-oracle",
        "oracle",
        oracle_shop.url(),
        include_schemas=[oracle_shop.owner, oracle_shop.ops],
    )
    worker.drain()
    with metastore.pool.connection() as conn:
        conn.execute("UPDATE sync_jobs SET run_after = now()")
    worker.drain()
    yield source
    worker.close()


def test_an_oracle_source_is_synced_profiled_and_linked(metastore, synced, oracle_shop):
    failed = [
        (j.kind, j.error)
        for j in metastore.jobs.recent(synced.id, 100)
        if j.status == JobStatus.FAILED
    ]
    assert failed == []
    assert metastore.sources.get(synced.id).status == SourceStatus.READY
    schema = metastore.catalog.load_schema(synced.id)
    orders = schema.get_table(f"{oracle_shop.owner}.ORDERS")
    status = next(c for c in orders.columns if c.name == "STATUS")
    assert {v.value for v in status.profile.top_values} == {
        "pending",
        "paid",
        "shipped",
        "cancelled",
    }
    [visits] = [
        r
        for r in metastore.catalog.relationships(synced.id)
        if r["child"].endswith("VISITS.CUSTOMER_ID")
    ]
    assert visits["parent"].endswith("CUSTOMERS.ID")
    assert visits["origin"] == "inferred"


def test_names_match_whatever_case_a_query_uses(metastore, synced, oracle_shop):
    schema = metastore.catalog.load_schema(synced.id)
    owner = oracle_shop.owner
    query = (
        f'SELECT o.status, t."target" FROM {owner.lower()}.orders o '
        f"JOIN {owner}.CUSTOMERS c ON c.id = o.customer_id "
        f'JOIN "{oracle_shop.ops}"."Targets" t ON t."country" = c.country'
    )

    assert tables_in_sql(query, schema, "oracle", owner) == [
        f"{owner}.ORDERS",
        f"{owner}.CUSTOMERS",
        f"{oracle_shop.ops}.Targets",
    ]
    assert catalog_problems(query, schema, "oracle", owner) == []
    problems = catalog_problems(
        f"SELECT nope FROM {owner}.orders", schema, "oracle", owner
    )
    assert problems and "nope" in problems[0].lower()


def _add(api, admin, oracle_shop):
    url = oracle_shop.url().replace(":Datalyst_ro1@", "@")
    created = api.post(
        "/api/sources",
        headers=admin,
        json={
            "name": "oracle-shop",
            "connection": {"url": url, "password": "Datalyst_ro1"},
            "include_schemas": [oracle_shop.owner],
        },
    )
    assert created.status_code == 201, created.text
    return created.json()


def test_asking_an_oracle_source(api, admin, analyst, replies, oracle_shop):
    source = _add(api, admin, oracle_shop)
    assert source["kind"] == "oracle"
    replies(
        sql_reply("SELECT COUNT(*) FROM order_lines"),
        sql_reply(
            "SELECT status, COUNT(*) AS n FROM orders GROUP BY status "
            "ORDER BY n DESC FETCH FIRST 10 ROWS ONLY"
        ),
    )
    answer = api.post(
        f"/api/sources/{source['id']}/ask",
        headers=analyst,
        json={"question": "Orders per status?"},
    ).json()

    assert answer["attempts"] == 2, answer
    assert answer["result"]["row_count"] == 4
    assert f"{oracle_shop.owner}.ORDERS" in answer["tables"]
    system = replies.llm.prompts[0]
    assert "Oracle SQL query for a Oracle Database" in system
    assert "FETCH FIRST n ROWS ONLY" in system and "LIMIT" not in system

    for query in (
        "DELETE FROM orders",
        "SELECT utl_http.request('http://x') FROM dual",
    ):
        blocked = api.post(
            f"/api/sources/{source['id']}/query", headers=analyst, json={"sql": query}
        )
        assert blocked.status_code == 400

    shown = api.get(f"/api/sources/{source['id']}/connection", headers=admin).json()
    assert shown["kind"] == "oracle" and shown["has_password"] is True
    assert "Datalyst_ro1" not in str(shown)


def test_testing_a_connection(api, admin, oracle_shop):
    def test(**connection):
        response = api.post(
            "/api/sources/test-connection",
            headers=admin,
            json={"connection": {"url": oracle_shop.url(), **connection}},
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


def test_an_ai_tool_uses_an_oracle_source_over_mcp(
    api, admin, analyst, replies, oracle_shop
):
    _add(api, admin, oracle_shop)
    secret = new_token(api, analyst)["secret"]
    replies(sql_reply("SELECT id FROM orders ORDER BY id FETCH FIRST 3 ROWS ONLY"))

    answer, error = call(
        api, secret, "ask", source="oracle-shop", question="First 3 orders?"
    )
    assert error is None and answer["rows_returned"] == 3
    refused, error = call(
        api, secret, "run_sql", source="oracle-shop", sql="DROP TABLE orders"
    )
    assert refused is None and error
