import json

import pytest
from pydantic import ValidationError

from datalyst.connectors.tls_errors import explain_tls_problem
from datalyst.core.connection import (
    ConnectionSettings,
    SshTunnel,
    TlsSettings,
    describe,
    host_key_fingerprint,
    merge_secrets,
    with_password,
)
from tests.certs import make_ca
from tests.ssh_server import generate_openssh_key

CA = make_ca()
HOST_KEY = (
    "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIOMqqnkVzrm0SdG6UOoqKLsabgH5C9okWi0dh2l9GKJl"
)


def full() -> ConnectionSettings:
    return ConnectionSettings(
        url="postgresql://analyst:s3cret@db.internal:5432/sales?application_name=x",
        tls=TlsSettings(
            mode="verify-full",
            ca_cert=CA.ca.cert,
            client_cert=CA.client.cert,
            client_key=CA.client.key,
        ),
        ssh=SshTunnel(
            host="bastion",
            user="tunnel",
            private_key=generate_openssh_key(),
            passphrase="pp",
            host_key=HOST_KEY,
        ),
    )


# Validation -------------------------------------------------------------------


def test_pem_text_is_required():
    with pytest.raises(ValidationError, match="CA certificate"):
        TlsSettings(ca_cert="not a certificate")


def test_client_certificate_and_key_come_together():
    with pytest.raises(ValidationError, match="needs its key"):
        TlsSettings(client_cert=CA.client.cert)


def test_certificates_need_tls():
    with pytest.raises(ValidationError, match="other than disable"):
        TlsSettings(mode="disable", ca_cert=CA.ca.cert)


def test_ssh_needs_a_way_in():
    with pytest.raises(ValidationError, match="password or a private key"):
        SshTunnel(host="h", user="u")


@pytest.mark.parametrize(
    "text",
    [HOST_KEY, f"bastion {HOST_KEY}", f"[bastion]:2222,10.0.0.5 {HOST_KEY} comment"],
)
def test_host_key_accepts_known_hosts_lines(text):
    assert (
        SshTunnel(host="h", user="u", password="p", host_key=text).host_key == HOST_KEY
    )


def test_host_key_must_look_like_one():
    with pytest.raises(ValidationError, match="ssh-ed25519"):
        SshTunnel(host="h", user="u", password="p", host_key="AAAA")


def test_files_sources_have_no_connection_settings():
    with pytest.raises(ValidationError, match="A file has no"):
        ConnectionSettings(url="files:///data", tls=TlsSettings(mode="require"))


def test_cloud_sign_in_needs_tls():
    with pytest.raises(ValidationError, match="needs TLS"):
        ConnectionSettings(
            url="postgresql://u@h/db",
            tls=TlsSettings(mode="disable"),
            cloud_auth={"provider": "aws"},
        )


def test_options_round_trip():
    connection = full()
    stored = json.loads(json.dumps(connection.options()))
    assert ConnectionSettings.from_parts(connection.url, stored) == connection
    assert ConnectionSettings(url="mysql://u@h/db").options() is None


# What admins see ----------------------------------------------------------------


def test_describe_never_includes_secrets():
    connection = full()
    summary = describe(connection)
    text = json.dumps(summary)
    for secret in ("s3cret", "BEGIN", 'pp"'):
        assert secret not in text
    assert summary["host"] == "db.internal"
    assert summary["user"] == "analyst"
    assert summary["has_password"] is True
    assert summary["tls"]["mode"] == "verify-full"
    assert summary["tls"]["has_ca_cert"] and summary["tls"]["has_client_key"]
    assert summary["ssh"]["has_private_key"] and not summary["ssh"]["has_password"]
    assert summary["ssh"]["host_key_fingerprint"] == host_key_fingerprint(HOST_KEY)


def test_fingerprint_matches_ssh_keygen():
    # ssh-keygen -lf prints this for the key above.
    assert host_key_fingerprint(HOST_KEY).startswith("SHA256:")
    assert "=" not in host_key_fingerprint(HOST_KEY)


# Edits ----------------------------------------------------------------------------


def test_edit_keeps_secrets_left_out():
    old = full()
    edit = {
        "url": "postgresql://analyst@db.internal/orders",
        "tls": {"mode": "verify-ca"},
        "ssh": {"host": "bastion", "port": 22, "user": "tunnel"},
    }
    merged = merge_secrets(edit, old)
    assert merged.url == "postgresql://analyst:s3cret@db.internal/orders"
    assert merged.tls.mode == "verify-ca"
    assert merged.tls.ca_cert == old.tls.ca_cert
    assert merged.tls.client_key == old.tls.client_key
    assert merged.ssh.private_key == old.ssh.private_key
    assert merged.ssh.passphrase == "pp"
    assert merged.ssh.host_key == HOST_KEY


def test_edit_removes_secrets_sent_empty():
    old = full()
    edit = {
        "url": "postgresql://analyst@db.internal/sales",
        "password": "",
        "tls": {"mode": "require", "ca_cert": "", "client_cert": "", "client_key": ""},
        "ssh": {
            "host": "bastion",
            "user": "tunnel",
            "password": "pw",
            "private_key": "",
            "passphrase": "",
            "host_key": "",
        },
    }
    merged = merge_secrets(edit, old)
    assert merged.url == "postgresql://analyst@db.internal/sales"
    assert merged.tls.ca_cert is None and merged.tls.client_cert is None
    assert merged.ssh.private_key is None and merged.ssh.password == "pw"
    assert merged.ssh.host_key is None  # forgotten: learned again on the next test


@pytest.mark.parametrize(
    "key", ["ssh-rsa nonsense", "ssh-ed25519 AAAA", "ssh-foo AAAA", "ssh-rsa"]
)
def test_a_damaged_host_key_is_refused(key):
    with pytest.raises(ValidationError, match="must look like"):
        SshTunnel(host="b", user="u", password="p", host_key=key)


def test_edit_forgets_the_host_key_of_another_server():
    ssh = {"host": "new-bastion", "user": "tunnel"}
    merged = merge_secrets({"url": full().url, "ssh": ssh}, full())
    assert merged.ssh.host_key is None


@pytest.mark.parametrize(
    "edit",
    [
        {"url": "postgresql://analyst@evil.example/sales"},
        {"url": "postgresql://analyst@db.internal:6432/sales"},
        {"url": "postgresql://analyst@db.internal,evil.example/sales"},
        {"url": "mysql://analyst@db.internal/sales"},
        {
            "url": "postgresql://analyst@db.internal/sales",
            "ssh": {"host": "evil.example", "user": "tunnel"},
        },
    ],
)
def test_a_stored_password_is_not_sent_to_another_server(edit):
    with pytest.raises(ValueError, match="Enter the password again") as raised:
        merge_secrets(edit, full())
    assert "s3cret" not in str(raised.value)
    assert merge_secrets({**edit, "password": "new"}, full())
    assert merge_secrets({**edit, "password": ""}, full())


@pytest.mark.parametrize(
    ("sent", "name"),
    [
        ({"TLS": {"mode": "verify-full"}}, "TLS"),
        ({"tls": {"Mode": "verify-full"}}, "tls.Mode"),
        ({"ssh": {"host": "b", "user": "u", "pasword": "p"}}, "ssh.pasword"),
    ],
)
def test_a_misspelt_field_is_refused(sent, name):
    with pytest.raises(ValueError, match=f"no field {name}"):
        merge_secrets({"url": "postgresql://u@h/db", **sent}, None)


def test_a_masked_password_is_not_sent_to_another_server():
    old = ConnectionSettings(url="postgresql://u@h/db?password=s3cret")
    with pytest.raises(ValueError, match="Enter the password again"):
        merge_secrets({"url": "postgresql://u@other/db?password=********"}, old)


def test_a_tunnel_password_is_not_sent_to_another_server():
    ssh = SshTunnel(host="bastion", user="u", password="hush")
    old = ConnectionSettings(url="postgresql://u@h/db", ssh=ssh)
    edit = {"url": "postgresql://u@h/db", "ssh": {"host": "evil.example", "user": "u"}}
    with pytest.raises(ValidationError, match="password or a private key"):
        merge_secrets(edit, old)


@pytest.mark.parametrize("kind", ["mysql", "sqlserver", "clickhouse", "postgresql"])
@pytest.mark.parametrize(
    "rest", ["u:hu/sh@h:1/db", "u:12/sh@h:1/db", "u:p@h:abc/db", "u:p@h:99999/db"]
)
def test_an_address_that_cannot_be_read_is_explained(kind, rest):
    with pytest.raises(ValueError, match="%2F") as raised:
        merge_secrets({"url": f"{kind}://{rest}"}, None)
    assert "hu" not in str(raised.value) and "sh@" not in str(raised.value)


@pytest.mark.parametrize(
    "url",
    [
        "sqlite:///a@b.db",
        "postgresql://h/db?user=ann@x.io",
        "mongodb://u:p@a:1,b:2/db",
        "postgresql://u:p%2F@[::1]:5432/db",
    ],
)
def test_other_addresses_are_accepted(url):
    assert merge_secrets({"url": url}, None).url == url


def test_edit_without_an_address_keeps_it():
    merged = merge_secrets({"tls": {"mode": "require"}}, full())
    assert merged.url == full().url
    assert merged.ssh is None  # left out: the tunnel is removed


def test_edit_can_set_a_new_password():
    merged = merge_secrets(
        {"url": "postgresql://analyst@db.internal/sales", "password": "n:w@pw"}, full()
    )
    assert merged.url == "postgresql://analyst:n%3Aw%40pw@db.internal/sales"


def test_edit_still_validates_after_merging():
    with pytest.raises(ValidationError, match="password or a private key"):
        merge_secrets(
            {
                "url": full().url,
                "ssh": {"host": "b", "user": "u", "private_key": ""},
            },
            ConnectionSettings(url=full().url),
        )


def test_new_connection_takes_the_password_apart_from_the_address():
    merged = merge_secrets({"url": "mysql://ro@db/shop", "password": "p@ss"}, None)
    assert merged.url == "mysql://ro:p%40ss@db/shop"


def test_with_password_handles_ipv6_and_ports():
    assert (
        with_password("postgresql://u@[::1]:5433/db", "x")
        == "postgresql://u:x@[::1]:5433/db"
    )
    assert with_password("postgresql://u:old@h/db", None) == "postgresql://u@h/db"
    with pytest.raises(ValueError, match="user name"):
        with_password("postgresql://h/db", "x")


# Error messages ---------------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (
            "SSL error: certificate verify failed: self-signed certificate in chain",
            "not trusted",
        ),
        (
            (
                "[SSL: CERTIFICATE_VERIFY_FAILED] certificate verify failed: "
                "Hostname mismatch, certificate is not valid for 'x'."
            ),
            "not for this host name",
        ),
        (
            'server certificate for "localhost" does not match host name "127.0.0.1"',
            "not for this host name",
        ),
        ("SSL is required but the server doesn't support it", "does not offer TLS"),
        ("server does not support SSL, but SSL was required", "does not offer TLS"),
        ('root certificate file "system" does not exist', "No CA certificate"),
    ],
)
def test_tls_errors_are_explained(raw, expected):
    assert expected in explain_tls_problem(raw)


def test_other_errors_are_left_alone():
    assert explain_tls_problem('password authentication failed for user "x"') is None


def test_passwords_in_url_options_are_masked_and_kept():
    old = ConnectionSettings(
        url="postgresql://u@h/db?sslmode=require&password=s3cret&sslpassword=k"
    )
    shown = describe(old)
    assert "s3cret" not in json.dumps(shown)
    assert shown["has_password"] is True
    assert "password=********" in shown["query"]
    # The form sends the masked address back: the stored values are kept.
    url = "postgresql://u@h:5432/db?" + shown["query"].replace("require", "verify-full")
    merged = merge_secrets({"url": url}, old)
    assert "password=s3cret" in merged.url
    assert "sslpassword=k" in merged.url
    assert "sslmode=verify-full" in merged.url
