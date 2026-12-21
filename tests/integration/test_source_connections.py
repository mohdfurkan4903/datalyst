"""Connections stored encrypted, edited without re-sending secrets, and tested
through the API, including an SSH tunnel whose host key is learned once."""

import json
from urllib.parse import urlsplit

import pytest

from datalyst.connectors.connection import ConnectionSettings, SshTunnel, TlsSettings
from datalyst.core.exceptions import ConfigurationError
from datalyst.metastore import Metastore
from datalyst.security.secrets import PREFIX, SecretBox
from tests.certs import make_ca
from tests.ssh_server import SshServer

KEY = "integration-test-secret-key"
NEW_KEY = "rotated-integration-test-key"
CA = make_ca()


def _raw(store: Metastore, source_id: int) -> dict:
    with store.pool.connection() as conn:
        return conn.execute(
            "SELECT connection_url, connection_options FROM data_sources WHERE id = %s",
            (source_id,),
        ).fetchone()


def _connection() -> ConnectionSettings:
    return ConnectionSettings(
        url="postgresql://analyst:pa55word@db.internal/sales",
        tls=TlsSettings(mode="verify-full", ca_cert=CA.ca.cert),
        ssh=SshTunnel(host="bastion", user="t", password="ssh-pa55"),
    )


# Storage ------------------------------------------------------------------------


def test_connections_are_encrypted_at_rest(metastore):
    store = Metastore(metastore.pool, SecretBox((KEY,)))
    source = store.sources.create("sales", "postgresql", _connection())
    raw = _raw(store, source.id)
    assert raw["connection_url"].startswith(PREFIX)
    assert raw["connection_options"].startswith(PREFIX)
    for secret in ("pa55word", "ssh-pa55", "BEGIN CERTIFICATE", "db.internal"):
        assert secret not in json.dumps(raw)
    assert store.sources.connection(source.id) == _connection()
    assert store.sources.connection_url(source.id) == _connection().url


def test_without_a_key_connections_stay_readable(metastore):
    plain = Metastore(metastore.pool, SecretBox())
    source = plain.sources.create("sales", "postgresql", _connection())
    assert _raw(plain, source.id)["connection_url"] == _connection().url
    assert plain.sources.connection(source.id) == _connection()


def test_migrate_encrypts_what_was_stored_before_the_key(metastore):
    plain = Metastore(metastore.pool, SecretBox())
    source = plain.sources.create("sales", "postgresql", _connection())
    keyed = Metastore(metastore.pool, SecretBox((KEY,)))
    keyed.migrate()
    assert _raw(keyed, source.id)["connection_url"].startswith(PREFIX)
    assert keyed.sources.connection(source.id) == _connection()
    assert keyed.sources.reencrypt() == 0  # nothing left to do


def test_rotating_the_key(metastore):
    old = Metastore(metastore.pool, SecretBox((KEY,)))
    source = old.sources.create("sales", "postgresql", _connection())
    before = _raw(old, source.id)

    new_only = Metastore(metastore.pool, SecretBox((NEW_KEY,)))
    with pytest.raises(ConfigurationError, match="DATALYST_PREVIOUS_SECRET_KEYS"):
        new_only.sources.connection(source.id)

    rotating = Metastore(metastore.pool, SecretBox((NEW_KEY, KEY)))
    rotating.migrate()
    assert _raw(rotating, source.id) != before
    assert new_only.sources.connection(source.id) == _connection()


def test_changing_the_address_keeps_the_other_settings(metastore):
    store = Metastore(metastore.pool, SecretBox((KEY,)))
    source = store.sources.create("sales", "postgresql", _connection())
    store.sources.set_connection_url(source.id, "postgresql://analyst:x@db2/sales")
    connection = store.sources.connection(source.id)
    assert connection.url == "postgresql://analyst:x@db2/sales"
    assert connection.tls == _connection().tls and connection.ssh == _connection().ssh


# API ------------------------------------------------------------------------------


@pytest.fixture
def ssh_server():
    server = SshServer()
    yield server
    server.close()


def _fields(api, **extra) -> dict:
    """The shop database as the connection form sends it."""
    parts = urlsplit(api.database_url)
    url = f"postgresql://{parts.username}@{parts.hostname}:{parts.port}{parts.path}"
    return {"url": url, "password": parts.password, **extra}


def _tunnel(server: SshServer, **extra) -> dict:
    return {
        "host": "127.0.0.1",
        "port": server.port,
        "user": server.user,
        "password": server.password,
        **extra,
    }


def test_add_a_source_through_an_ssh_tunnel(api, admin, ssh_server):
    response = api.post(
        "/api/sources",
        headers=admin,
        json={
            "name": "via-bastion",
            "connection": _fields(api, ssh=_tunnel(ssh_server)),
        },
    )
    assert response.status_code == 201, response.text
    source_id = response.json()["id"]
    assert ssh_server.channels_opened >= 1

    shown = api.get(f"/api/sources/{source_id}/connection", headers=admin).json()
    assert shown["has_password"] is True
    assert shown["ssh"]["has_password"] is True
    assert shown["ssh"]["host_key_fingerprint"].startswith("SHA256:")
    # Only whether secrets are set, never the secrets themselves.
    assert "password" not in shown and "password" not in shown["ssh"]
    assert ssh_server.password not in json.dumps(shown)

    # The host key seen on the first test was saved and is now enforced.
    stored = api.app.state.services.metastore.sources.connection(source_id)
    assert stored.ssh.host_key == ssh_server.host_key_line

    # Running a query uses the tunnel too.
    before = ssh_server.channels_opened
    response = api.post(
        f"/api/sources/{source_id}/query",
        headers=admin,
        json={"sql": "SELECT count(*) AS n FROM customers"},
    )
    assert response.status_code == 200, response.text
    assert response.json()["rows"][0][0] > 0
    assert ssh_server.channels_opened > before


def test_editing_keeps_secrets_that_are_not_sent(api, admin, ssh_server):
    created = api.post(
        "/api/sources",
        headers=admin,
        json={"name": "edit-me", "connection": _fields(api, ssh=_tunnel(ssh_server))},
    ).json()
    # Change only the TLS mode; no password, no SSH password sent.
    edit = _fields(api, tls={"mode": "prefer"}, ssh=_tunnel(ssh_server, password=None))
    edit.pop("password")
    response = api.patch(
        f"/api/sources/{created['id']}", headers=admin, json={"connection": edit}
    )
    assert response.status_code == 200, response.text
    stored = api.app.state.services.metastore.sources.connection(created["id"])
    assert stored.tls.mode == "prefer"
    assert stored.ssh.password == ssh_server.password
    assert urlsplit(stored.url).password == urlsplit(api.database_url).password
    assert stored.ssh.host_key == ssh_server.host_key_line


def test_a_changed_ssh_host_key_is_refused(api, admin, ssh_server):
    created = api.post(
        "/api/sources",
        headers=admin,
        json={"name": "pinned", "connection": _fields(api, ssh=_tunnel(ssh_server))},
    ).json()
    impostor = SshServer()
    try:
        # Same address and port as far as Datalyst knows: point the source
        # at the impostor by editing only the port, keeping the saved key.
        edit = _fields(
            api,
            ssh=_tunnel(impostor, host_key=ssh_server.host_key_line, password=None),
        )
        response = api.patch(
            f"/api/sources/{created['id']}", headers=admin, json={"connection": edit}
        )
    finally:
        impostor.close()
    assert response.status_code == 400
    assert "different host key" in response.json()["error"]["message"]


def test_test_connection_reports_problems_without_saving(api, admin):
    response = api.post(
        "/api/sources/test-connection",
        headers=admin,
        json={"connection": _fields(api, tls={"mode": "verify-full"})},
    )
    assert response.status_code == 400
    # The test metastore's Postgres has TLS off.
    assert (
        "TLS" in response.json()["error"]["message"]
        or "SSL" in response.json()["error"]["message"]
    )
    assert api.get("/api/sources", headers=admin).json() == []

    ok = api.post(
        "/api/sources/test-connection",
        headers=admin,
        json={"connection": _fields(api, tls={"mode": "disable"})},
    )
    assert ok.status_code == 200, ok.text
    assert ok.json()["connection"]["tls"]["mode"] == "disable"


def test_invalid_settings_are_a_clear_400(api, admin):
    response = api.post(
        "/api/sources",
        headers=admin,
        json={
            "name": "bad",
            "connection": _fields(api, ssh={"host": "b", "user": "u"}),
        },
    )
    assert response.status_code == 400
    assert "password or a private key" in response.json()["error"]["message"]


def test_a_source_cannot_change_kind(api, admin, shop):
    response = api.patch(
        f"/api/sources/{shop}",
        headers=admin,
        json={"connection": {"url": "mysql://u:p@127.0.0.1:3307/shop"}},
    )
    assert response.status_code == 400
    assert "postgresql" in response.json()["error"]["message"]


def test_analysts_cannot_see_connections(api, analyst, shop):
    assert (
        api.get(f"/api/sources/{shop}/connection", headers=analyst).status_code == 403
    )
    assert (
        api.post(
            "/api/sources/test-connection",
            headers=analyst,
            json={"connection": {"url": "postgresql://u@h/db"}},
        ).status_code
        == 403
    )


def test_the_plain_url_still_works(api, admin, shop):
    shown = api.get(f"/api/sources/{shop}/connection", headers=admin).json()
    assert shown["kind"] == "postgresql" and shown["tls"] is None


def test_uploaded_files_have_no_connection_to_change(api, admin):
    from tests.integration.test_api import upload

    source = upload(api, admin, "conn-files").json()["id"]
    response = api.patch(
        f"/api/sources/{source}",
        headers=admin,
        json={"connection": {"url": "postgresql://u@h/db"}},
    )
    assert response.status_code == 400
    assert "no connection" in response.json()["error"]["message"]
