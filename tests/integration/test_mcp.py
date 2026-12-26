"""The MCP server, spoken to over HTTP the way an AI tool does."""

import json
import re

import pytest

from datalyst.bootstrap import build_service
from tests.integration.api_client import login, user_id
from tests.unit.fakes import sql_reply

pytestmark = pytest.mark.integration

ACCEPT = "application/json, text/event-stream"


def new_token(api, headers, name="Claude", days=30):
    response = api.post(
        "/api/tokens", headers=headers, json={"name": name, "days": days}
    )
    assert response.status_code == 201, response.text
    return response.json()


def rpc(api, secret, method, params=None, **headers):
    sent = {"Accept": ACCEPT, "Content-Type": "application/json", **headers}
    if secret is not None:
        sent["Authorization"] = f"Bearer {secret}"
    return api.post(
        "/mcp",
        headers=sent,
        json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}},
    )


def call(api, secret, tool, **arguments):
    """A tool call: (structured result, error text or None)."""
    response = rpc(api, secret, "tools/call", {"name": tool, "arguments": arguments})
    assert response.status_code == 200, response.text
    body = response.json()
    assert "error" not in body, body
    result = body["result"]
    if result.get("isError"):
        # The SDK names the tool before the message: keep just the message.
        text = result["content"][0]["text"]
        return None, text.split(f"Error executing tool {tool}: ", 1)[-1]
    return result["structuredContent"], None


@pytest.fixture
def secret(api, analyst):
    return new_token(api, analyst)["secret"]


# Connecting ------------------------------------------------------------------


def test_an_ai_tool_connects_and_finds_the_tools(api, secret):
    init = rpc(
        api,
        secret,
        "initialize",
        {
            "protocolVersion": "2025-06-18",
            "capabilities": {},
            "clientInfo": {"name": "test", "version": "1"},
        },
    )
    assert init.status_code == 200
    assert "list_sources" in init.json()["result"]["instructions"]

    tools = rpc(api, secret, "tools/list").json()["result"]["tools"]
    assert sorted(t["name"] for t in tools) == [
        "ask",
        "describe_source",
        "list_sources",
        "run_sql",
    ]
    assert all(t["annotations"]["readOnlyHint"] for t in tools)
    assert not any(t["annotations"]["destructiveHint"] for t in tools)


@pytest.mark.parametrize(
    ("authorization", "message"),
    [
        (None, "Send a Datalyst access token"),
        ("Bearer ", "Send a Datalyst access token"),
        ("Basic abc", "Send a Datalyst access token"),
        ("Bearer dlst_not-a-real-token", "Invalid access token."),
        ("Bearer eyJhbGciOiJIUzI1NiJ9.e30.x", "Invalid access token."),
    ],
)
def test_calls_without_a_valid_token_are_refused(api, authorization, message):
    headers = {"Accept": ACCEPT, "Content-Type": "application/json"}
    if authorization is not None:
        headers["Authorization"] = authorization
    response = api.post(
        "/mcp",
        headers=headers,
        json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
    )
    assert response.status_code == 401
    assert response.headers["www-authenticate"].startswith("Bearer")
    assert response.json()["error"]["message"].startswith(message)


def test_a_web_sign_in_does_not_open_mcp_and_a_token_does_not_open_the_api(
    api, analyst, secret
):
    web_token = analyst["Authorization"].removeprefix("Bearer ")
    assert rpc(api, web_token, "tools/list").status_code == 401

    refused = api.get("/api/auth/me", headers={"Authorization": f"Bearer {secret}"})
    assert refused.status_code == 401
    assert "only work with the MCP server" in refused.json()["error"]["message"]
    # Not even to make more tokens with it.
    assert (
        api.post(
            "/api/tokens",
            headers={"Authorization": f"Bearer {secret}"},
            json={"name": "x"},
        ).status_code
        == 401
    )


def test_revoked_expired_and_blocked_tokens_stop_working_at_once(
    api, admin, analyst, metastore
):
    first = new_token(api, analyst, "first")
    second = new_token(api, analyst, "second")
    assert rpc(api, first["secret"], "tools/list").status_code == 200

    assert (
        api.delete(f"/api/tokens/{first['token']['id']}", headers=analyst).status_code
        == 204
    )
    assert rpc(api, first["secret"], "tools/list").status_code == 401

    with metastore.pool.connection() as conn:
        conn.execute(
            "UPDATE access_tokens SET expires_at = now() - interval '1 second' "
            "WHERE id = %s",
            (second["token"]["id"],),
        )
    expired = rpc(api, second["secret"], "tools/list")
    assert expired.status_code == 401
    assert "expired" in expired.json()["error"]["message"]

    third = new_token(api, analyst, "third")
    api.patch(
        f"/api/users/{user_id(api, admin)}", headers=admin, json={"active": False}
    )
    blocked = rpc(api, third["secret"], "tools/list")
    assert blocked.status_code == 401
    assert "blocked" in blocked.json()["error"]["message"]


def test_admins_can_switch_mcp_off(api, admin, secret):
    api.put("/api/settings", headers=admin, json={"values": {"mcp.enabled": False}})
    off = rpc(api, secret, "tools/list")
    assert off.status_code == 404
    assert "turned off" in off.json()["error"]["message"]
    assert api.get("/api/auth/me", headers=admin).json()["mcp"]["enabled"] is False

    api.put("/api/settings", headers=admin, json={"reset": ["mcp.enabled"]})
    assert rpc(api, secret, "tools/list").status_code == 200


# Managing tokens -------------------------------------------------------------


def test_tokens_are_shown_once_and_kept_only_as_a_hash(api, analyst, metastore):
    created = new_token(api, analyst, "  My   laptop  ", days=7)
    secret, token = created["secret"], created["token"]
    assert secret.startswith("dlst_") and len(secret) > 40
    assert token["name"] == "My laptop"
    assert secret.startswith(token["prefix"]) and len(token["prefix"]) < 20
    assert "secret" not in json.dumps(api.get("/api/tokens", headers=analyst).json())

    with metastore.pool.connection() as conn:
        stored = conn.execute("SELECT * FROM access_tokens").fetchone()
    assert secret not in json.dumps(stored, default=str)

    assert rpc(api, secret, "tools/list").status_code == 200
    [listed] = api.get("/api/tokens", headers=analyst).json()
    assert listed["last_used_at"] is not None


def test_tokens_belong_to_their_owner(api, admin, analyst):
    mine = new_token(api, analyst)["token"]
    theirs = new_token(api, admin, "admin's")["token"]

    assert [t["id"] for t in api.get("/api/tokens", headers=analyst).json()] == [
        mine["id"]
    ]
    assert api.get("/api/tokens?everyone=true", headers=analyst).status_code == 403
    everyone = api.get("/api/tokens?everyone=true", headers=admin).json()
    assert {t["user_email"] for t in everyone} == {
        "analyst@example.com",
        "admin@example.com",
    }

    assert api.delete(f"/api/tokens/{theirs['id']}", headers=analyst).status_code == 404
    assert api.delete(f"/api/tokens/{mine['id']}", headers=admin).status_code == 204
    assert api.delete(f"/api/tokens/{mine['id']}", headers=admin).status_code == 404
    assert api.get("/api/tokens", headers=analyst).json() == []


@pytest.mark.parametrize(
    ("body", "status"),
    [
        ({"name": "", "days": 30}, 422),
        ({"name": "   ", "days": 30}, 400),
        ({"name": "x" * 101, "days": 30}, 422),
        ({"name": "x", "days": 0}, 422),
        ({"name": "x", "days": 366}, 400),
    ],
)
def test_token_requests_are_checked(api, analyst, body, status):
    assert api.post("/api/tokens", headers=analyst, json=body).status_code == status


def test_admins_choose_how_long_tokens_may_last(api, admin, analyst):
    api.put("/api/settings", headers=admin, json={"values": {"mcp.token_max_days": 30}})
    refused = api.post("/api/tokens", headers=analyst, json={"name": "x", "days": 31})
    assert "between 1 and 30 days" in refused.json()["error"]["message"]
    assert (
        api.get("/api/auth/me", headers=analyst).json()["mcp"]["token_max_days"] == 30
    )
    new_token(api, analyst, days=30)


def test_a_user_can_hold_a_limited_number_of_tokens(api, analyst):
    from datalyst.services.auth import MAX_TOKENS_PER_USER

    for index in range(MAX_TOKENS_PER_USER):
        new_token(api, analyst, f"tool {index}")
    refused = api.post("/api/tokens", headers=analyst, json={"name": "one more"})
    assert refused.status_code == 400
    assert "delete one" in refused.json()["error"]["message"]


def test_removing_a_user_removes_their_tokens(api, admin, analyst, metastore):
    secret = new_token(api, analyst)["secret"]
    assert (
        api.delete(f"/api/users/{user_id(api, admin)}", headers=admin).status_code
        == 204
    )
    assert rpc(api, secret, "tools/list").status_code == 401
    with metastore.pool.connection() as conn:
        assert (
            conn.execute("SELECT count(*) AS n FROM access_tokens").fetchone()["n"] == 0
        )


# Data sources and access rules -----------------------------------------------


def test_only_sources_the_user_may_use_are_listed_or_usable(
    api, admin, analyst, shop, secret
):
    listed, error = call(api, secret, "list_sources")
    assert [s["name"] for s in listed["sources"]] == ["shop"]

    api.put(
        f"/api/sources/{shop}/access",
        headers=admin,
        json={"open_to_all": False, "user_ids": []},
    )
    listed, _ = call(api, secret, "list_sources")
    assert listed["sources"] == []
    assert "ask a Datalyst admin" in listed["hint"]

    for tool, arguments in (
        ("describe_source", {"source": "shop"}),
        ("ask", {"question": "How many orders?", "source": str(shop)}),
        ("run_sql", {"sql": "SELECT 1", "source": "shop"}),
    ):
        result, error = call(api, secret, tool, **arguments)
        assert result is None
        assert "cannot use any data source" in error

    # Access given back counts on the next call, with the same token.
    api.put(
        f"/api/sources/{shop}/access",
        headers=admin,
        json={"open_to_all": False, "user_ids": [user_id(api, admin)]},
    )
    listed, _ = call(api, secret, "list_sources")
    assert [s["id"] for s in listed["sources"]] == [shop]


def test_sources_are_found_by_id_or_name_in_any_case(api, admin, analyst, shop, secret):
    for reference in (str(shop), "shop", "SHOP", " shop "):
        described, error = call(api, secret, "describe_source", source=reference)
        assert error is None, (reference, error)
        assert described["source"]["id"] == shop

    _, error = call(api, secret, "describe_source", source="warehouse")
    assert 'No data source "warehouse"' in error
    assert "shop (id" in error

    # With one source it is the default; with two the tool must say which.
    described, _ = call(api, secret, "describe_source")
    assert described["source"]["name"] == "shop"
    second = api.post(
        "/api/sources",
        headers=admin,
        json={"name": "shop-copy", "url": api.database_url},
    )
    assert second.status_code == 201, second.text
    second = second.json()["id"]
    api.put(
        f"/api/sources/{second}/access",
        headers=admin,
        json={"open_to_all": True, "user_ids": []},
    )
    _, error = call(api, secret, "describe_source")
    assert "Say which data source" in error
    described, _ = call(api, secret, "describe_source", source="SHOP-COPY")
    assert described["source"]["name"] == "shop-copy"
    described, _ = call(api, secret, "describe_source", source=str(second))
    assert described["source"]["id"] == second


def test_a_source_can_be_described_page_by_page_and_searched(api, secret, shop):
    described, _ = call(api, secret, "describe_source", source="shop", limit=2)
    assert described["total_tables"] >= 4
    assert described["returned"] == 2
    assert described["next_offset"] == 2
    tables = {t["name"]: t for t in described["tables"]}
    assert all(t["columns"] for t in tables.values())

    everything, _ = call(api, secret, "describe_source", source="shop", limit=100)
    assert everything["next_offset"] is None
    orders = next(t for t in everything["tables"] if t["name"] == "public.orders")
    columns = {c["name"]: c for c in orders["columns"]}
    assert columns["id"].get("primary_key") is True
    assert any("references" in c for c in orders["columns"])

    found, _ = call(api, secret, "describe_source", source="shop", search="ORDER_ITEMS")
    assert [t["name"] for t in found["tables"]] == ["public.order_items"]
    none, _ = call(api, secret, "describe_source", source="shop", search="zzz")
    assert none["tables"] == [] and "note" not in none

    _, error = call(api, secret, "describe_source", source="shop", limit=1000)
    assert error is not None


def test_example_values_follow_the_sources_data_policy(api, admin, secret, shop):
    def example_values():
        described, _ = call(api, secret, "describe_source", source="shop", limit=100)
        return [
            c["example_values"]
            for t in described["tables"]
            for c in t["columns"]
            if "example_values" in c
        ]

    api.patch(f"/api/sources/{shop}", headers=admin, json={"llm_data_policy": "names"})
    assert example_values() == []


# Asking and querying ---------------------------------------------------------


def test_asking_returns_the_sql_rows_and_a_trace_marked_as_mcp(
    api, analyst, secret, shop, replies, traced
):
    replies(
        sql_reply("SELECT status, count(*) AS n FROM public.orders GROUP BY status")
    )
    answer, error = call(api, secret, "ask", question="Orders per status?")
    assert error is None
    assert answer["status"] == "success"
    assert answer["source"] == "shop"
    assert answer["sql"].startswith("SELECT status")
    assert answer["columns"] == ["status", "n"]
    assert answer["row_count"] == answer["rows_returned"] == 4
    assert answer["truncated"] is False
    assert answer["history_id"] and answer["conversation_id"]

    # The same history and trace as a question asked in the web app.
    history = api.get(f"/api/history/{answer['history_id']}", headers=analyst).json()
    assert history["trace_id"] == answer["trace_id"]
    [trace] = api.get("/api/traces?channel=mcp", headers=analyst).json()
    assert trace["trace_id"] == answer["trace_id"]
    assert trace["channel"] == "mcp"
    assert api.get("/api/traces?channel=web", headers=analyst).json() == []

    # A follow-up builds on the conversation.
    replies(sql_reply("SELECT count(*) FROM public.orders WHERE status = 'paid'"))
    follow, _ = call(
        api,
        secret,
        "ask",
        question="and only the paid ones?",
        conversation_id=answer["conversation_id"],
    )
    assert follow["conversation_id"] == answer["conversation_id"]
    assert "Orders per status?" in replies.llm.prompts[-1]


def test_an_instruction_is_noted_for_the_conversation(api, secret, shop, replies):
    replies("NOTED")
    answer, error = call(api, secret, "ask", question="Use the orders table for sales")

    assert error is None
    assert answer["status"] == "noted" and answer["sql"] is None
    assert "conversation_id" in answer["noted"] and answer["conversation_id"]


def test_someone_elses_conversation_cannot_be_continued(
    api, admin, secret, shop, replies
):
    replies(sql_reply("SELECT 1"))
    theirs = api.post(
        f"/api/sources/{shop}/ask", headers=admin, json={"question": "One?"}
    ).json()
    _, error = call(
        api,
        secret,
        "ask",
        question="and two?",
        conversation_id=theirs["conversation_id"],
    )
    assert "does not exist" in error


def test_large_results_are_capped_and_marked_truncated(
    api, admin, secret, shop, replies
):
    replies(sql_reply("SELECT id FROM public.orders ORDER BY id"))
    answer, _ = call(api, secret, "ask", question="All order ids", max_rows=5)
    assert answer["rows"] == [[1], [2], [3], [4], [5]]
    assert answer["rows_returned"] == 5 and answer["truncated"] is True

    api.put("/api/settings", headers=admin, json={"values": {"mcp.max_rows": 3}})
    queried, _ = call(
        api, secret, "run_sql", sql="SELECT id FROM public.orders", max_rows=50
    )
    assert queried["rows_returned"] == 3 and queried["truncated"] is True

    small, _ = call(api, secret, "run_sql", sql="SELECT 1 AS one")
    assert small["rows"] == [[1]] and small["truncated"] is False


def test_the_number_of_rows_is_only_told_when_it_is_known(
    api, admin, secret, shop, replies
):
    query = "SELECT n FROM generate_series(1, 2000) AS n"
    replies(sql_reply(query))
    answer, _ = call(api, secret, "ask", question="All numbers")
    queried, _ = call(api, secret, "run_sql", sql=query)
    for result in (answer, queried):
        assert result["row_count"] is None and result["truncated"] is True
        assert result["values_cut"] is False


def test_long_values_are_cut_and_marked(api, admin, secret, shop, replies):
    query = "SELECT id, repeat('x', 3000000) AS body FROM public.orders LIMIT 2"
    replies(sql_reply(query))
    answer, _ = call(api, secret, "ask", question="Two orders with their text")
    queried, _ = call(api, secret, "run_sql", sql=query)
    for result in (answer, queried):
        assert (result["truncated"], result["values_cut"]) == (False, True)
        assert result["row_count"] == 2
        assert len(json.dumps(result)) < 1_000_000

    replies(sql_reply(query))
    asked = api.post(
        f"/api/sources/{shop}/ask", headers=admin, json={"question": "Two orders?"}
    ).json()["result"]
    assert (asked["truncated"], asked["more_rows"]) == (True, False)


def test_declined_and_failed_questions(api, secret, shop, replies):
    replies("CANNOT_ANSWER: read-only access only")
    declined, error = call(api, secret, "ask", question="Delete all orders")
    assert error is None
    assert declined["status"] == "declined"
    assert declined["declined"] == "read-only access only"
    assert "rows" not in declined

    hinted = "Paid orders? Use orders.id to join order_items.order_id"
    replies(*[sql_reply("SELECT * FROM public.nope")] * 3)
    _, error = call(api, secret, "ask", question=hinted)
    assert error.startswith("Datalyst could not answer")
    assert "Last SQL tried: SELECT * FROM public.nope" in error
    chat = int(re.search(r"pass conversation_id (\d+)\.$", error)[1])
    replies(sql_reply("SELECT count(*) FROM public.orders"))
    again, _ = call(api, secret, "ask", question="Try again", conversation_id=chat)
    assert again["conversation_id"] == chat
    assert hinted in replies.llm.prompts[-1]  # what it says to use still counts

    _, error = call(api, secret, "ask", question="   ")
    assert error == "The question is empty."
    _, error = call(api, secret, "ask", question="x" * 2001)
    assert error is not None


def test_model_failures_do_not_reveal_internals(api, secret, shop, replies):
    class RateLimited(Exception):
        status_code = 429

    def limited(messages):
        raise RateLimited("org_secret quota")

    _, error = call(api, secret, "ask", question="no model replies left")
    assert re.fullmatch(
        r"The AI model could not answer\. Try again; if it keeps failing, an admin "
        r"can check it on the AI model page\.\n"
        r"To continue this conversation, pass conversation_id \d+\.",
        error,
    )
    replies.llm.invoke = limited
    _, error = call(api, secret, "ask", question="limited")
    assert "usage limit" in error and "org_secret" not in error


def test_unexpected_errors_are_hidden(api, secret, shop, monkeypatch):
    from datalyst.services import QuestionService

    def broken(*args, **kwargs):
        raise RuntimeError("password=hunter2 at /srv/secret.py")

    monkeypatch.setattr(QuestionService, "run_sql", broken)
    _, error = call(api, secret, "run_sql", sql="SELECT 1")
    assert "hunter2" not in error
    assert error.startswith("Something went wrong in Datalyst")


def test_run_sql_refuses_writes_and_unknown_tables(api, analyst, secret, shop, traced):
    result, error = call(
        api, secret, "run_sql", sql="SELECT count(*) AS n FROM public.orders"
    )
    assert result["rows"] == [[2000]]
    [trace] = api.get("/api/traces?operation=query", headers=analyst).json()
    assert trace["channel"] == "mcp" and trace["trace_id"] == result["trace_id"]

    for sql in (
        "DELETE FROM public.orders",
        "DROP TABLE public.orders",
        "SELECT 1; DELETE FROM public.orders",
        "SELECT pg_sleep(10)",
        "SELECT * FROM public.nope",
    ):
        result, error = call(api, secret, "run_sql", sql=sql)
        assert result is None and error, sql

    _, error = call(api, secret, "run_sql", sql="  ")
    assert error == "The SQL is empty."


def test_admins_reach_every_source_and_lose_it_when_demoted(api, admin, analyst, shop):
    secret = new_token(api, admin)["secret"]
    api.put(
        f"/api/sources/{shop}/access",
        headers=admin,
        json={"open_to_all": False, "user_ids": []},
    )
    listed, _ = call(api, secret, "list_sources")
    assert [s["name"] for s in listed["sources"]] == ["shop"]

    # A second admin demotes the first: the token keeps working, as an analyst.
    api.post(
        "/api/users",
        headers=admin,
        json={
            "email": "boss@example.com",
            "password": "boss-password-123",
            "role": "admin",
        },
    )
    boss = login(api, "boss@example.com", "boss-password-123")
    admin_id = user_id(api, boss, "admin@example.com")
    api.patch(f"/api/users/{admin_id}", headers=boss, json={"role": "analyst"})
    listed, _ = call(api, secret, "list_sources")
    assert listed["sources"] == []


def test_old_expired_tokens_are_purged(api, analyst, metastore):
    token = new_token(api, analyst)["token"]
    with metastore.pool.connection() as conn:
        conn.execute(
            "UPDATE access_tokens SET expires_at = now() - interval '40 days' "
            "WHERE id = %s",
            (token["id"],),
        )
    assert metastore.tokens.purge_expired(older_than_days=30) == 1
    assert api.get("/api/tokens", headers=analyst).json() == []


def test_without_an_ai_model_only_questions_fail(
    api, metastore, config, secret, admin, shop, monkeypatch
):
    """An AI tool writes its own SQL, so it needs no model on our side."""
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    settings = config.current().model_copy(
        update={"llm_provider": "openai", "llm_api_key": None, "llm_base_url": None}
    )
    monkeypatch.setattr(
        api.app.state.services.registry,
        "_factory",
        lambda source: build_service(settings, metastore, source),
    )

    result, error = call(api, secret, "run_sql", sql="SELECT 1 AS one")
    assert error is None and result["rows"] == [[1]]
    _, error = call(api, secret, "describe_source", source="shop")
    assert error is None

    _, error = call(api, secret, "ask", question="How many orders?")
    assert "No API key" in error
    asked = api.post(
        f"/api/sources/{shop}/ask", headers=admin, json={"question": "How many?"}
    )
    assert asked.status_code == 400 and "No API key" in asked.text
    # No empty chat is left behind.
    assert api.get("/api/conversations", headers=admin).json() == []


def test_a_question_without_a_source_is_routed_or_offered(
    api, admin, analyst, secret, shop, replies
):
    second = api.post(
        "/api/sources",
        headers=admin,
        json={"name": "shop-copy", "url": api.database_url},
    ).json()["id"]
    replies(
        "SOURCE: shop-copy\nOTHERS: NONE\nSURE: YES",
        sql_reply("SELECT 1 AS one"),
        sql_reply("SELECT 2 AS two"),
        "SOURCE: shop\nOTHERS: shop-copy\nSURE: NO",
    )
    answer, error = call(api, secret, "ask", question="One?")
    assert error is None and answer["source"] == "shop-copy"
    chat = answer["conversation_id"]
    answer, error = call(api, secret, "ask", question="Two?", conversation_id=chat)
    assert error is None and answer["rows"] == [[2]]
    assert answer["source"] == "shop-copy"

    offered, error = call(api, secret, "ask", question="How many orders?")
    assert error is None and offered["status"] == "choose_source"
    assert offered["recommended"] == {"id": shop, "name": "shop"}
    assert offered["alternatives"] == [{"id": second, "name": "shop-copy"}]
