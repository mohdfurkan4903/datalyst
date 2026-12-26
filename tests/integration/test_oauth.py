"""AI tools connecting by signing the user in: the whole flow over HTTP, and
the ways to misuse it."""

import base64
import re
from threading import BoundedSemaphore
from urllib.parse import parse_qs, urlsplit

import pytest

from datalyst.security import passwords
from datalyst.services.oauth import pkce_challenge
from tests.integration.api_client import ANALYST_PASSWORD, user_id
from tests.integration.test_mcp import call, new_token, rpc

pytestmark = pytest.mark.integration

ORIGIN = "http://testserver"
REDIRECT = "https://chatgpt.com/connector_platform_oauth_redirect"
VERIFIER = "v" * 64
EMAIL = "analyst@example.com"


def register(api, **metadata):
    body = {
        "client_name": "ChatGPT",
        "redirect_uris": [REDIRECT],
        "token_endpoint_auth_method": "none",
        **metadata,
    }
    response = api.post("/oauth/register", json=body)
    assert response.status_code == 201, response.text
    return response.json()


def request_for(client, **changes):
    params = {
        "client_id": client["client_id"],
        "redirect_uri": client["redirect_uris"][0],
        "response_type": "code",
        "state": "s&<1>",
        "code_challenge": pkce_challenge(VERIFIER),
        "code_challenge_method": "S256",
        "resource": ORIGIN + "/mcp",
        "scope": "datalyst offline_access",
        **changes,
    }
    return {k: v for k, v in params.items() if v is not None}


def decide(api, params, email=EMAIL, password=ANALYST_PASSWORD, decision="allow"):
    return api.post(
        "/oauth/authorize",
        data={**params, "email": email, "password": password, "decision": decision},
        follow_redirects=False,
    )


def answer(response):
    assert response.status_code == 303, response.text
    query = parse_qs(urlsplit(response.headers["location"]).query)
    return {k: v[0] for k, v in query.items()}


def get_code(api, client, **changes):
    return answer(decide(api, request_for(client, **changes)))["code"]


def exchange(api, client, code, **changes):
    form = {
        "grant_type": "authorization_code",
        "client_id": client["client_id"],
        "code": code,
        "redirect_uri": client["redirect_uris"][0],
        "code_verifier": VERIFIER,
        "resource": ORIGIN + "/mcp",
        **changes,
    }
    return api.post(
        "/oauth/token", data={k: v for k, v in form.items() if v is not None}
    )


def refresh(api, client, token, **changes):
    return api.post(
        "/oauth/token",
        data={
            "grant_type": "refresh_token",
            "client_id": client["client_id"],
            "refresh_token": token,
            **changes,
        },
    )


def connect(api, client):
    response = exchange(api, client, get_code(api, client))
    assert response.status_code == 200, response.text
    return response.json()


def works(api, access) -> bool:
    status = rpc(api, access, "tools/list").status_code
    assert status in (200, 401)
    return status == 200


def refused(response, error, status=400):
    assert response.status_code == status, response.text
    assert response.json()["error"] == error


@pytest.fixture
def client(api):
    return register(api)


# The whole flow ----------------------------------------------------------------


def test_an_app_discovers_connects_and_asks(api, analyst, shop):
    challenge = rpc(api, None, "tools/list")
    assert challenge.status_code == 401
    where = re.search(
        r'resource_metadata="([^"]+)"', challenge.headers["www-authenticate"]
    )[1]
    resource = api.get(where).json()
    assert resource["resource"] == ORIGIN + "/mcp"
    assert api.get("/.well-known/oauth-protected-resource").json() == resource
    [issuer] = resource["authorization_servers"]
    server = api.get(issuer + "/.well-known/oauth-authorization-server").json()
    assert server["issuer"] == issuer
    assert server["code_challenge_methods_supported"] == ["S256"]

    client = register(api)
    assert "client_secret" not in client
    params = request_for(client)
    page = api.get(server["authorization_endpoint"], params=params)
    assert page.status_code == 200
    assert "ChatGPT" in page.text and "chatgpt.com" in page.text
    assert "frame-ancestors 'none'" in page.headers["content-security-policy"]
    assert page.headers["cache-control"] == "no-store"

    sent = answer(decide(api, params))
    assert sent["state"] == "s&<1>"
    assert sent["iss"] == issuer

    response = exchange(api, client, sent["code"])
    assert response.headers["cache-control"] == "no-store"
    tokens = response.json()
    assert tokens["token_type"] == "Bearer" and tokens["expires_in"] == 3600
    assert tokens["scope"] == "datalyst"

    result, error = call(api, tokens["access_token"], "list_sources")
    assert error is None
    assert [s["name"] for s in result["sources"]] == ["shop"]
    rows, error = call(
        api, tokens["access_token"], "run_sql", source="shop", sql="SELECT 1 AS one"
    )
    assert error is None and rows["rows"]

    [app] = api.get("/api/connections", headers=analyst).json()
    assert app["name"] == "ChatGPT" and app["returns_to"] == "chatgpt.com"
    assert app["last_used_at"]


def test_an_app_token_opens_only_mcp(api, client):
    tokens = connect(api, client)
    for token in tokens["access_token"], tokens["refresh_token"]:
        headers = {"Authorization": f"Bearer {token}"}
        assert api.get("/api/sources", headers=headers).status_code == 401
        assert api.get("/api/connections", headers=headers).status_code == 401
    assert not works(api, tokens["refresh_token"])


def test_a_bad_token_is_told_to_sign_in(api):
    header = rpc(api, "dlso_nope", "tools/list").headers["www-authenticate"]
    assert 'error="invalid_token"' in header and "resource_metadata=" in header


# Approval ----------------------------------------------------------------------


def test_wrong_password_shows_the_page_again_without_leaking(api, client):
    page = decide(api, request_for(client), password="wrong-password-1")
    assert page.status_code == 401
    assert "Wrong email or password" in page.text
    assert "wrong-password-1" not in page.text
    assert EMAIL in page.text


def test_too_many_sign_ins_at_once_are_told_to_try_again(api, client, monkeypatch):
    monkeypatch.setattr(passwords, "_running_or_waiting", BoundedSemaphore(1))
    with passwords._a_turn():
        page = decide(api, request_for(client))
        body = {"email": EMAIL, "password": "wrong-password-1"}
        refused = [api.post("/api/auth/login", json=body) for _ in range(12)]
    assert "Try again in a moment" in page.text and EMAIL in page.text
    assert {response.status_code for response in refused} == {429}
    # Nobody's password was checked, so nothing counts as a wrong one.
    assert decide(api, request_for(client)).status_code == 303


def test_password_guessing_locks_the_account_here_too(api, client):
    for _ in range(10):
        decide(api, request_for(client), password="wrong-password-1")
    page = decide(api, request_for(client))
    assert page.status_code == 401 and "Too many wrong passwords" in page.text


def test_cancel_tells_the_app(api, client):
    sent = answer(decide(api, request_for(client), "", "", decision="deny"))
    assert sent["error"] == "access_denied"
    assert sent["iss"] == ORIGIN and "code" not in sent


def test_nothing_is_approved_without_the_allow_button(api, client):
    params = {**request_for(client), "email": EMAIL, "password": ANALYST_PASSWORD}
    sent = answer(api.post("/oauth/authorize", data=params, follow_redirects=False))
    assert sent["error"] == "access_denied"
    # Nor by a link: the page only shows the form.
    page = api.get("/oauth/authorize", params={**params, "decision": "allow"})
    assert page.status_code == 200 and "Sign in and allow" in page.text


def test_app_text_cannot_inject_html(api):
    evil = register(api, client_name='<script>x</script>"\u202e\x00 A' + "b" * 200)
    page = api.get(
        "/oauth/authorize", params=request_for(evil, state='"><script>y</script>')
    )
    assert page.status_code == 200
    assert "<script" not in page.text and "\u202e" not in page.text
    assert len(evil["client_name"]) <= 80


@pytest.mark.parametrize(
    "changes",
    [
        {"client_id": "dlsc_unknown"},
        {"client_id": "a\x00b"},
        {"client_id": None},
        {"redirect_uri": "https://evil.example.com/"},
        {"redirect_uri": REDIRECT + "/more"},
        {"redirect_uri": REDIRECT + "?x=1"},
        {"redirect_uri": "javascript:alert(1)"},
    ],
)
def test_never_redirects_to_an_unknown_address(api, client, changes):
    params = request_for(client, **changes)
    for response in (
        api.get("/oauth/authorize", params=params, follow_redirects=False),
        decide(api, params),
        decide(api, params, decision="deny"),
    ):
        assert response.status_code == 400
        assert "location" not in response.headers


@pytest.mark.parametrize(
    ("changes", "error"),
    [
        ({"response_type": "token"}, "unsupported_response_type"),
        ({"code_challenge": None}, "invalid_request"),
        ({"code_challenge_method": "plain"}, "invalid_request"),
        ({"code_challenge_method": None}, "invalid_request"),
        ({"resource": "https://other.example.com/mcp"}, "invalid_target"),
    ],
)
def test_a_bad_request_does_not_forward_the_browser(api, client, changes, error):
    # Anyone can register an app: forwarding would make Datalyst links an open
    # redirect to any site.
    params = request_for(client, **changes)
    for response in (
        api.get("/oauth/authorize", params=params, follow_redirects=False),
        decide(api, params),
    ):
        assert response.status_code == 400, error
        assert "location" not in response.headers


@pytest.mark.parametrize(
    "headers",
    [
        {"Sec-Fetch-Site": "cross-site"},
        {"Sec-Fetch-Site": "same-site"},
        {"Sec-Fetch-Site": "none"},
        {"Origin": "https://evil.example.com"},
        {"Origin": "null"},
    ],
)
@pytest.mark.parametrize("decision", ["allow", "deny"])
def test_other_sites_cannot_send_the_form(api, client, headers, decision):
    form = {"email": EMAIL, "password": ANALYST_PASSWORD, "decision": decision}
    response = api.post(
        "/oauth/authorize",
        data={**request_for(client), **form},
        headers=headers,
        follow_redirects=False,
    )
    assert response.status_code == 403
    assert "location" not in response.headers


@pytest.mark.parametrize(
    "headers", [{"Sec-Fetch-Site": "same-origin"}, {"Origin": ORIGIN}]
)
def test_our_own_page_can_send_the_form(api, client, headers):
    form = {"email": EMAIL, "password": ANALYST_PASSWORD, "decision": "allow"}
    response = api.post(
        "/oauth/authorize",
        data={**request_for(client), **form},
        headers=headers,
        follow_redirects=False,
    )
    assert "code" in answer(response)


def test_strangers_cannot_send_large_bodies_or_files(api, client):
    for path in ("token", "register", "revoke", "authorize"):
        large = api.post(f"/oauth/{path}", files={"client_id": ("a", b"x" * 70_000)})
        assert large.status_code == 413, path
    small = api.post("/oauth/token", files={"client_id": (None, client["client_id"])})
    refused(small, "invalid_client", 401)


def test_odd_text_in_the_login_is_just_a_wrong_login(api, client):
    page = decide(api, request_for(client), email="a\x00b@example.com", password="\x00")
    assert page.status_code == 401 and "Wrong email or password" in page.text
    login = api.post("/api/auth/login", json={"email": "a\x00@b.co", "password": "x"})
    assert login.status_code in (401, 422)


def test_parallel_use_of_a_code_or_refresh_token(api, client):
    from concurrent.futures import ThreadPoolExecutor

    code = get_code(api, client)
    with ThreadPoolExecutor(8) as pool:
        results = list(pool.map(lambda _: exchange(api, client, code), range(8)))
    assert [r.status_code for r in results].count(200) == 1
    tokens = connect(api, client)["refresh_token"]
    with ThreadPoolExecutor(8) as pool:
        results = list(pool.map(lambda _: refresh(api, client, tokens), range(8)))
    assert {r.status_code for r in results} == {200}
    assert all(works(api, r.json()["access_token"]) for r in results)


def test_an_app_on_this_computer_may_use_any_port(api):
    client = register(api, redirect_uris=["http://127.0.0.1/callback"])
    uri = "http://127.0.0.1:53111/callback"
    page = api.get("/oauth/authorize", params=request_for(client, redirect_uri=uri))
    assert "an app on this computer" in page.text
    code = get_code(api, client, redirect_uri=uri)
    refused(exchange(api, client, code), "invalid_grant")  # another port
    assert exchange(api, client, code, redirect_uri=uri).status_code == 200
    other = request_for(client, redirect_uri="http://127.0.0.1:53111/other")
    assert decide(api, other).status_code == 400


# Registration --------------------------------------------------------------------


@pytest.mark.parametrize(
    "uris",
    [
        None,
        [],
        "https://a.example.com",
        ["http://a.example.com/cb"],
        ["https://user@a.example.com/cb"],
        ["https://a.example.com/cb#x"],
        ["https:///cb"],
        ["javascript:alert(1)"],
        ["data:text/html,x"],
        ["ms-msdt:/id"],
        ["search-ms:query=x"],
        ["chrome://settings"],
        ["CURSOR2://x"],
        ["https://a.example.com/\r\nX: y"],
        ["https://ex\u0430mple.com/cb"],
        ["/relative"],
        [REDIRECT] * 11,
        [REDIRECT, 5],
        ["http://[::1/cb"],
    ],
)
def test_unsafe_redirect_addresses_are_refused(api, uris):
    response = api.post("/oauth/register", json={"redirect_uris": uris})
    refused(response, "invalid_redirect_uri")


def test_registration_checks_the_rest(api):
    good = {"redirect_uris": [REDIRECT]}
    for bad in (
        {"token_endpoint_auth_method": "private_key_jwt"},
        {"grant_types": ["client_credentials"]},
        {"response_types": ["token"]},
    ):
        refused(
            api.post("/oauth/register", json={**good, **bad}), "invalid_client_metadata"
        )
    for body in ("[]", "nope", "\xff"):
        refused(api.post("/oauth/register", content=body), "invalid_client_metadata")
    for uri in ("cursor://anysphere.cursor/cb", "com.example.app:/cb"):
        assert register(api, redirect_uris=[uri])


def test_only_the_newest_unapproved_apps_are_kept(api, metastore, monkeypatch, client):
    get_code(api, client)  # approved: stays
    monkeypatch.setattr("datalyst.services.oauth.service.MAX_UNUSED_CLIENTS", 2)
    ids = [register(api)["client_id"] for _ in range(4)]
    assert [metastore.oauth.client(i) is not None for i in ids] == [
        False,
        False,
        True,
        True,
    ]
    assert metastore.oauth.client(client["client_id"])


# Tokens --------------------------------------------------------------------------


@pytest.mark.parametrize(
    "changes",
    [
        {"code_verifier": "w" * 64},
        {"code_verifier": None},
        {"code_verifier": "short"},
        {"redirect_uri": "https://evil.example.com/"},
        {"code": "wrong"},
        {"code": None},
    ],
)
def test_a_code_needs_its_proof(api, client, changes):
    code = get_code(api, client)
    refused(exchange(api, client, **{"code": code, **changes}), "invalid_grant")


def test_a_code_belongs_to_one_app(api, client):
    code = get_code(api, client)
    refused(exchange(api, register(api), code), "invalid_grant")


def test_using_a_code_twice_disconnects_the_app(api, client):
    code = get_code(api, client)
    access = exchange(api, client, code).json()["access_token"]
    assert works(api, access)
    refused(exchange(api, client, code), "invalid_grant")
    assert not works(api, access)


def test_a_code_expires(api, client, metastore):
    code = get_code(api, client)
    with metastore.pool.connection() as conn:
        conn.execute("UPDATE oauth_codes SET expires_at = now()")
    refused(exchange(api, client, code), "invalid_grant")


def test_a_token_for_another_server_is_not_issued(api, client):
    code = get_code(api, client)
    response = exchange(api, client, code, resource="https://other.example.com/mcp")
    refused(response, "invalid_target")


def test_other_grants_and_apps_are_refused(api, client):
    refused(exchange(api, client, "x", grant_type="password"), "unsupported_grant_type")
    refused(api.post("/oauth/token"), "invalid_client", 401)
    refused(exchange(api, client, "x", client_id="dlsc_x"), "invalid_client", 401)


@pytest.mark.parametrize("method", ["client_secret_basic", "client_secret_post"])
def test_an_app_with_a_secret_must_prove_it(api, method):
    client = register(api, token_endpoint_auth_method=method)
    secret = client["client_secret"]
    code = get_code(api, client)
    refused(exchange(api, client, code), "invalid_client", 401)
    refused(exchange(api, client, code, client_secret="no"), "invalid_client", 401)
    if method == "client_secret_post":
        assert exchange(api, client, code, client_secret=secret).status_code == 200
        return
    pair = base64.b64encode(f"{client['client_id']}:{secret}".encode()).decode()
    form = {
        "grant_type": "authorization_code",
        "code": code,
        "redirect_uri": REDIRECT,
        "code_verifier": VERIFIER,
    }
    for header, status in ("Basic !!", 401), (f"Basic {pair}", 200):
        sent = api.post("/oauth/token", data=form, headers={"Authorization": header})
        assert sent.status_code == status, sent.text


def test_refreshing_replaces_the_tokens(api, client):
    first = connect(api, client)
    second = refresh(api, client, first["refresh_token"]).json()
    assert second["refresh_token"] != first["refresh_token"]
    assert works(api, second["access_token"])
    # A retry just after is fine, and does not cut the others off.
    third = refresh(api, client, first["refresh_token"])
    assert third.status_code == 200
    assert works(api, second["access_token"])
    refused(refresh(api, register(api), second["refresh_token"]), "invalid_grant")
    refused(refresh(api, client, second["access_token"]), "invalid_grant")


def test_reusing_an_old_refresh_token_disconnects_the_app(api, client, metastore):
    first = connect(api, client)
    second = refresh(api, client, first["refresh_token"]).json()
    with metastore.pool.connection() as conn:
        conn.execute(
            "UPDATE oauth_tokens SET replaced_at = now() - interval '5 minutes' "
            "WHERE replaced_at IS NOT NULL"
        )
    refused(refresh(api, client, first["refresh_token"]), "invalid_grant")
    assert not works(api, second["access_token"])
    refused(refresh(api, client, second["refresh_token"]), "invalid_grant")


def test_access_tokens_and_connections_expire(api, client, metastore):
    tokens = connect(api, client)
    with metastore.pool.connection() as conn:
        conn.execute("UPDATE oauth_tokens SET expires_at = now() WHERE kind = 'access'")
    assert not works(api, tokens["access_token"])
    tokens = refresh(api, client, tokens["refresh_token"]).json()
    assert works(api, tokens["access_token"])
    with metastore.pool.connection() as conn:
        conn.execute("UPDATE oauth_connections SET expires_at = now()")
    assert not works(api, tokens["access_token"])
    refused(refresh(api, client, tokens["refresh_token"]), "invalid_grant")
    metastore.oauth.purge()
    with metastore.pool.connection() as conn:
        left = conn.execute("SELECT count(*) AS n FROM oauth_connections").fetchone()
    assert left["n"] == 0


def test_secrets_are_stored_only_as_hashes(api, metastore):
    client = register(api, token_endpoint_auth_method="client_secret_post")
    code = get_code(api, client)
    tokens = exchange(api, client, code, client_secret=client["client_secret"]).json()
    with metastore.pool.connection() as conn:
        stored = " ".join(
            str(conn.execute(f"SELECT * FROM {table}").fetchall())
            for table in ("oauth_clients", "oauth_codes", "oauth_tokens")
        )
    for secret in (
        client["client_secret"],
        code,
        tokens["access_token"],
        tokens["refresh_token"],
    ):
        assert secret not in stored


# Ending access -------------------------------------------------------------------


def test_disconnecting_ends_access_at_once(api, client, analyst, admin):
    tokens = connect(api, client)
    [app] = api.get("/api/connections", headers=analyst).json()
    assert api.get("/api/connections", headers=admin).json() == []
    assert api.get("/api/connections?everyone=true", headers=analyst).status_code == 403
    everyone = api.get("/api/connections?everyone=true", headers=admin).json()
    assert [a["user_email"] for a in everyone] == [EMAIL]

    path = f"/api/connections/{app['id']}"
    assert api.delete(path, headers=analyst).status_code == 204
    assert not works(api, tokens["access_token"])
    refused(refresh(api, client, tokens["refresh_token"]), "invalid_grant")
    assert api.delete(path, headers=analyst).status_code == 404


def test_users_cannot_disconnect_each_other(api, client, analyst, admin):
    sent = answer(
        decide(api, request_for(client), "admin@example.com", "admin-password-123")
    )
    assert exchange(api, client, sent["code"]).status_code == 200
    [app] = api.get("/api/connections", headers=admin).json()
    response = api.delete(f"/api/connections/{app['id']}", headers=analyst)
    assert response.status_code == 404


def test_revoking_a_token_disconnects_the_app(api, client):
    tokens = connect(api, client)
    other = register(api)
    form = {"token": tokens["refresh_token"]}
    api.post("/oauth/revoke", data={**form, "client_id": other["client_id"]})
    assert works(api, tokens["access_token"])
    for _ in range(2):  # an unknown token is not an error
        response = api.post(
            "/oauth/revoke", data={**form, "client_id": client["client_id"]}
        )
        assert response.status_code == 200
    assert not works(api, tokens["access_token"])


def test_a_new_password_or_a_block_ends_access(api, client, analyst, admin):
    tokens = connect(api, client)
    pending = get_code(api, register(api))
    changed = api.post(
        "/api/auth/password",
        headers=analyst,
        json={"current_password": ANALYST_PASSWORD, "new_password": "new-password-456"},
    )
    assert changed.status_code == 204
    assert not works(api, tokens["access_token"])
    refused(refresh(api, client, tokens["refresh_token"]), "invalid_grant")
    assert pending

    code = answer(decide(api, request_for(client), password="new-password-456"))["code"]
    access = exchange(api, client, code).json()["access_token"]
    assert works(api, access)
    blocked = api.patch(
        f"/api/users/{user_id(api, admin)}", headers=admin, json={"active": False}
    )
    assert blocked.status_code == 200, blocked.text
    assert not works(api, access)


def test_a_code_dies_with_the_password(api, client, analyst):
    code = get_code(api, client)
    api.post(
        "/api/auth/password",
        headers=analyst,
        json={"current_password": ANALYST_PASSWORD, "new_password": "new-password-456"},
    )
    refused(exchange(api, client, code), "invalid_grant")


def test_admins_can_turn_it_off_and_tokens_keep_working(api, client, analyst, admin):
    access = connect(api, client)["access_token"]
    personal = new_token(api, analyst)["secret"]
    response = api.put(
        "/api/settings", headers=admin, json={"values": {"mcp.oauth_enabled": False}}
    )
    assert response.status_code == 200, response.text
    assert not works(api, access)
    assert works(api, personal)
    assert "resource_metadata" not in rpc(api, None, "x").headers["www-authenticate"]
    for path in ("oauth-authorization-server", "oauth-protected-resource/mcp"):
        assert api.get(f"/.well-known/{path}").status_code == 404
    assert api.get("/oauth/authorize").status_code == 404
    assert api.post("/oauth/token").status_code == 404
    assert api.post("/oauth/register", json={}).status_code == 404


# The address -----------------------------------------------------------------------


def test_turning_it_off_disconnects_for_good(api, client, analyst, admin):
    access = connect(api, client)["access_token"]
    assert works(api, access)
    for is_on in (False, True):
        values = {"values": {"mcp.oauth_enabled": is_on}}
        changed = api.put("/api/settings", headers=admin, json=values)
        assert changed.status_code == 200
        assert not works(api, access)
    assert api.get("/api/connections", headers=analyst).json() == []


def test_an_app_is_shown_with_the_address_it_was_approved_for(api, analyst, metastore):
    addresses = ["https://first.example/cb", "https://second.example/cb"]
    client = register(api, redirect_uris=addresses)
    changes = {"redirect_uri": addresses[1]}
    code = get_code(api, client, **changes)
    assert exchange(api, client, code, **changes).status_code == 200

    def shown():
        [app] = api.get("/api/connections", headers=analyst).json()
        return app["returns_to"]

    assert shown() == "second.example"
    with metastore.pool.connection() as conn:  # as connected before it was kept
        conn.execute("UPDATE oauth_connections SET redirect_uri = NULL")
    assert shown() == "first.example or second.example"


def test_the_address_follows_the_proxy_or_the_setting(api, admin):
    def issuer(**headers):
        path = "/.well-known/oauth-authorization-server"
        return api.get(path, headers=headers).json()["issuer"]

    assert (
        issuer(Host="data.example.com", **{"X-Forwarded-Proto": "https"})
        == "https://data.example.com"
    )
    assert issuer(Host='x" onload') == "http://localhost"
    api.put(
        "/api/settings",
        headers=admin,
        json={"values": {"mcp.public_url": "https://bi.example.com/"}},
    )
    assert issuer(Host="other") == "https://bi.example.com"
