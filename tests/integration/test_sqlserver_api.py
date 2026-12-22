"""A SQL Server source through the API: added, tested, asked and edited."""

from urllib.parse import unquote, urlsplit

import pytest

from tests.certs import make_ca
from tests.integration.test_mcp import call, new_token
from tests.unit.fakes import sql_reply

CA = make_ca()

pytestmark = pytest.mark.integration


def _fields(sqlserver_shop, **extra) -> dict:
    """The connection as the UI's separate fields send it: password apart."""
    parts = urlsplit(sqlserver_shop["read_only"])
    url = f"sqlserver://{parts.username}@{parts.hostname}:{parts.port}{parts.path}"
    return {"url": url, "password": unquote(parts.password), **extra}


def _add(api, admin, sqlserver_shop, **extra):
    created = api.post(
        "/api/sources",
        headers=admin,
        json={"name": "sqlserver-shop", "connection": _fields(sqlserver_shop, **extra)},
    )
    assert created.status_code == 201, created.text
    return created.json()


def test_asking_a_sql_server_source(api, admin, analyst, replies, sqlserver_shop):
    source = _add(api, admin, sqlserver_shop, tls={"mode": "require"})
    assert source["kind"] == "sqlserver"

    replies(
        sql_reply("SELECT COUNT(*) FROM [order_lines]"),
        sql_reply(
            "SELECT TOP (10) [status], COUNT(*) AS n FROM [dbo].[orders] "
            "GROUP BY [status] ORDER BY n DESC"
        ),
    )
    answer = api.post(
        f"/api/sources/{source['id']}/ask",
        headers=analyst,
        json={"question": "Orders per status?"},
    ).json()

    assert answer["attempts"] == 2, answer
    assert answer["result"]["row_count"] == 4
    assert "dbo.orders" in answer["tables"]
    assert "order_lines" in replies.llm.prompts[1]
    system = replies.llm.prompts[0]
    assert "T-SQL query for a SQL Server 20" in system
    assert "TOP (n)" in system and "LIMIT" not in system
    assert "TRY_CONVERT(date" in system

    blocked = api.post(
        f"/api/sources/{source['id']}/query",
        headers=analyst,
        json={"sql": "EXEC xp_cmdshell 'whoami'"},
    )
    assert blocked.status_code == 400


def test_test_connection_and_the_stored_summary(api, admin, sqlserver_shop):
    tested = api.post(
        "/api/sources/test-connection",
        headers=admin,
        json={"connection": _fields(sqlserver_shop)},
    )
    assert tested.status_code == 200, tested.text
    assert tested.json()["connection"]["kind"] == "sqlserver"

    wrong = api.post(
        "/api/sources/test-connection",
        headers=admin,
        json={"connection": {**_fields(sqlserver_shop), "password": "nope"}},
    )
    assert wrong.status_code == 400
    assert "Login failed" in wrong.json()["error"]["message"]

    source = _add(api, admin, sqlserver_shop)
    shown = api.get(f"/api/sources/{source['id']}/connection", headers=admin).json()
    assert shown["kind"] == "sqlserver"
    assert shown["database"] == sqlserver_shop["database"]
    assert shown["has_password"] is True
    assert "Datalyst-test" not in str(shown)


def test_editing_keeps_the_password_and_accepts_the_other_scheme(
    api, admin, sqlserver_shop
):
    source = _add(api, admin, sqlserver_shop)
    fields = _fields(sqlserver_shop)
    edited = api.patch(
        f"/api/sources/{source['id']}",
        headers=admin,
        json={
            "connection": {
                "url": fields["url"].replace("sqlserver://", "mssql://"),
                "tls": {"mode": "require"},
            }
        },
    )
    assert edited.status_code == 200, edited.text
    tested = api.post(
        "/api/sources/test-connection",
        headers=admin,
        json={"connection": {}, "source_id": source["id"]},
    )
    assert tested.status_code == 200, tested.text


def test_sign_in_methods_sql_server_lacks_are_refused_clearly(
    api, admin, sqlserver_shop
):
    for provider, name in (("aws", "AWS RDS"), ("gcp", "Google Cloud SQL")):
        response = api.post(
            "/api/sources/test-connection",
            headers=admin,
            json={
                "connection": {
                    **_fields(sqlserver_shop),
                    "password": "",
                    "cloud_auth": {"provider": provider},
                }
            },
        )
        assert response.status_code == 400, provider
        assert name in response.json()["error"]["message"]

    domain = api.post(
        "/api/sources/test-connection",
        headers=admin,
        json={"connection": {"url": "sqlserver://CORP%5Cann:pw@h/db"}},
    )
    assert domain.status_code == 400
    assert "Windows" in domain.json()["error"]["message"]

    certificate = api.post(
        "/api/sources/test-connection",
        headers=admin,
        json={
            "connection": {
                **_fields(sqlserver_shop),
                "tls": {
                    "mode": "require",
                    "client_cert": CA.client.cert,
                    "client_key": CA.client.key,
                },
            }
        },
    )
    assert certificate.status_code == 400
    assert "client certificates" in certificate.json()["error"]["message"]


def test_an_ai_tool_uses_a_sql_server_source_over_mcp(
    api, admin, analyst, replies, sqlserver_shop
):
    _add(api, admin, sqlserver_shop, tls={"mode": "require"})
    secret = new_token(api, analyst)["secret"]

    listed, error = call(api, secret, "list_sources")
    assert error is None
    assert [s["kind"] for s in listed["sources"]] == ["sqlserver"]

    replies(sql_reply("SELECT TOP (3) [id] FROM [dbo].[orders] ORDER BY [id]"))
    answer, error = call(
        api, secret, "ask", source="sqlserver-shop", question="First 3 orders?"
    )
    assert error is None
    assert len(answer["rows"]) == 3

    direct, error = call(
        api,
        secret,
        "run_sql",
        source="sqlserver-shop",
        sql="SELECT COUNT(*) AS n FROM [dbo].[orders]",
    )
    assert error is None
    assert len(direct["rows"]) == 1

    refused, error = call(
        api,
        secret,
        "run_sql",
        source="sqlserver-shop",
        sql="EXEC xp_cmdshell 'whoami'",
    )
    assert refused is None and error
