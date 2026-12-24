"""TLS modes, client certificates and SSH tunnels against real servers.

The servers come from ``tls_servers`` (Docker); the SSH server is the small
paramiko one in ``tests/ssh_server.py``.
"""

import os
import stat
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import paramiko
import pytest

from datalyst.connectors.connection import ConnectionSettings, SshTunnel, TlsSettings
from datalyst.connectors.mysql import MySQLDataSource
from datalyst.connectors.postgres import PostgresDataSource
from datalyst.connectors.tunnel import Tunnel
from datalyst.core.exceptions import ConfigurationError, QueryExecutionError
from tests.ssh_server import SshServer, generate_openssh_key

PG_SSL = "SELECT ssl FROM pg_stat_ssl WHERE pid = pg_backend_pid()"
MYSQL_SSL = "SHOW SESSION STATUS LIKE 'Ssl_version'"


def _postgres(url: str, **parts) -> PostgresDataSource:
    return PostgresDataSource(
        ConnectionSettings(url=url, **parts), connect_timeout_seconds=5
    )


def _check_pg(source: PostgresDataSource) -> bool:
    try:
        source.check()
        return source.execute(PG_SSL).rows[0][0]
    finally:
        source.close()


def _check_mysql(source: MySQLDataSource) -> str:
    try:
        source.check()
        return source.execute(MYSQL_SSL).rows[0][1]
    finally:
        source.close()


# One worker runs these, so the servers in Docker start once and not once each.
pytestmark = pytest.mark.xdist_group("tls_servers")


@pytest.fixture
def ssh_server():
    server = SshServer()
    yield server
    server.close()


# PostgreSQL ------------------------------------------------------------------


def test_postgres_verify_full_checks_ca_and_host_name(tls_servers):
    tls = TlsSettings(mode="verify-full", ca_cert=tls_servers.ca.ca.cert)
    assert _check_pg(_postgres(tls_servers.postgres_url(), tls=tls)) is True

    wrong_name = _postgres(tls_servers.postgres_url(host="127.0.0.1"), tls=tls)
    with pytest.raises(QueryExecutionError, match="not for this host name"):
        _check_pg(wrong_name)


def test_postgres_verify_ca_ignores_the_host_name(tls_servers):
    tls = TlsSettings(mode="verify-ca", ca_cert=tls_servers.ca.ca.cert)
    url = tls_servers.postgres_url(host="127.0.0.1")
    assert _check_pg(_postgres(url, tls=tls)) is True


def test_postgres_verify_without_the_ca_is_not_trusted(tls_servers):
    # No CA uploaded: the system's trusted CAs, which never signed the test CA.
    source = _postgres(tls_servers.postgres_url(), tls=TlsSettings(mode="verify-full"))
    with pytest.raises(QueryExecutionError, match="not trusted"):
        _check_pg(source)


def test_postgres_require_encrypts_without_checking(tls_servers):
    source = _postgres(
        tls_servers.postgres_url(host="127.0.0.1"), tls=TlsSettings(mode="require")
    )
    assert _check_pg(source) is True


def test_postgres_disable_is_refused_by_a_server_that_requires_tls(tls_servers):
    source = _postgres(tls_servers.postgres_url(), tls=TlsSettings(mode="disable"))
    with pytest.raises(QueryExecutionError, match="no encryption|pg_hba"):
        _check_pg(source)
    plain = _postgres(
        tls_servers.postgres_url(user="plain"), tls=TlsSettings(mode="disable")
    )
    assert _check_pg(plain) is False


def test_postgres_signs_in_with_a_client_certificate(tls_servers):
    ca = tls_servers.ca
    tls = TlsSettings(
        mode="verify-full",
        ca_cert=ca.ca.cert,
        client_cert=ca.client.cert,
        client_key=ca.client.key,
    )
    assert _check_pg(_postgres(tls_servers.postgres_url(user="certuser"), tls=tls))

    no_cert = _postgres(
        tls_servers.postgres_url(user="certuser"),
        tls=TlsSettings(mode="verify-full", ca_cert=ca.ca.cert),
    )
    with pytest.raises(QueryExecutionError, match="certificate"):
        _check_pg(no_cert)


def test_postgres_certificate_files_are_private_and_removed(tls_servers):
    ca = tls_servers.ca
    source = _postgres(
        tls_servers.postgres_url(user="certuser"),
        tls=TlsSettings(
            mode="verify-full",
            ca_cert=ca.ca.cert,
            client_cert=ca.client.cert,
            client_key=ca.client.key,
        ),
    )
    folder = Path(source._connection.parameters["sslkey"]).parent
    assert stat.S_IMODE(folder.stat().st_mode) == 0o700
    for name in ("ca.pem", "client.pem", "client.key"):
        assert stat.S_IMODE((folder / name).stat().st_mode) == 0o600
    source.check()
    source.close()
    assert not folder.exists()


def test_postgres_sslmode_in_the_address_still_works(tls_servers):
    url = tls_servers.postgres_url(host="127.0.0.1") + "?sslmode=require"
    assert _check_pg(_postgres(url)) is True


# MySQL and MariaDB -----------------------------------------------------------


def _mysql(url: str, **parts) -> MySQLDataSource:
    return MySQLDataSource(
        ConnectionSettings(url=url, **parts), connect_timeout_seconds=5
    )


def test_mysql_verify_full_checks_ca_and_host_name(tls_servers):
    tls = TlsSettings(mode="verify-full", ca_cert=tls_servers.ca.ca.cert)
    assert _check_mysql(_mysql(tls_servers.mysql_url(), tls=tls)).startswith("TLS")

    with pytest.raises(QueryExecutionError, match="not for this host name"):
        _check_mysql(_mysql(tls_servers.mysql_url(host="127.0.0.1"), tls=tls))


def test_mysql_verify_ca_ignores_the_host_name(tls_servers):
    tls = TlsSettings(mode="verify-ca", ca_cert=tls_servers.ca.ca.cert)
    url = tls_servers.mysql_url(host="127.0.0.1")
    assert _check_mysql(_mysql(url, tls=tls)).startswith("TLS")


def test_mysql_verify_without_the_ca_is_not_trusted(tls_servers):
    url = tls_servers.mysql_url() + "?ssl-mode=VERIFY_CA"
    with pytest.raises(QueryExecutionError, match="not trusted"):
        _check_mysql(_mysql(url))


def test_mysql_disable_and_default(tls_servers):
    off = _mysql(tls_servers.mysql_url(), tls=TlsSettings(mode="disable"))
    assert _check_mysql(off) == ""
    # By default TLS is used when the server offers it.
    assert _check_mysql(_mysql(tls_servers.mysql_url())).startswith("TLS")


def test_mysql_signs_in_with_a_client_certificate(tls_servers):
    ca = tls_servers.ca
    tls = TlsSettings(
        mode="verify-full",
        ca_cert=ca.ca.cert,
        client_cert=ca.client.cert,
        client_key=ca.client.key,
    )
    url = tls_servers.mysql_url(user="certuser")
    assert _check_mysql(_mysql(url, tls=tls)).startswith("TLS")

    no_cert = TlsSettings(mode="verify-full", ca_cert=ca.ca.cert)
    with pytest.raises(QueryExecutionError, match="Access denied"):
        _check_mysql(_mysql(url, tls=no_cert))


def test_mysql_client_certificate_must_match_its_key(tls_servers):
    from tests.certs import make_ca

    other = make_ca()
    with pytest.raises(ConfigurationError, match="don't work together"):
        _mysql(
            tls_servers.mysql_url(),
            tls=TlsSettings(
                mode="require",
                client_cert=tls_servers.ca.client.cert,
                client_key=other.client.key,
            ),
        )


def test_require_refuses_a_server_without_tls(tls_servers):
    url = tls_servers.mysql_url(port=tls_servers.mariadb_port, host="127.0.0.1")
    with pytest.raises(QueryExecutionError, match="does not offer TLS"):
        _check_mysql(_mysql(url, tls=TlsSettings(mode="require")))
    with pytest.raises(QueryExecutionError, match="does not offer TLS"):
        _check_mysql(_mysql(url + "?ssl=true"))
    # Prefer (the default) connects unencrypted.
    assert _check_mysql(_mysql(url)) == ""


# SSH tunnels -----------------------------------------------------------------


def _tunnel(server: SshServer, **overrides) -> SshTunnel:
    fields = {
        "host": "127.0.0.1",
        "port": server.port,
        "user": server.user,
        "password": server.password,
        "host_key": server.host_key_line,
    }
    fields.update(overrides)
    return SshTunnel(**fields)


def test_postgres_through_a_tunnel_still_checks_the_real_host_name(
    tls_servers, ssh_server
):
    tls = TlsSettings(mode="verify-full", ca_cert=tls_servers.ca.ca.cert)
    source = _postgres(tls_servers.postgres_url(), tls=tls, ssh=_tunnel(ssh_server))
    assert _check_pg(source) is True
    assert ssh_server.channels_opened >= 1


def test_an_empty_postgres_answer_comes_through_a_tunnel(tls_servers, ssh_server):
    """Asking for its columns once stopped the tunnel's own threads, for ever."""
    tls = TlsSettings(mode="verify-full", ca_cert=tls_servers.ca.ca.cert)
    source = _postgres(tls_servers.postgres_url(), tls=tls, ssh=_tunnel(ssh_server))
    try:
        result = source.execute("SELECT 1 AS n, 'a' AS b WHERE false")
    finally:
        source.close()
    assert (result.columns, result.rows) == (["n", "b"], [])


def test_mysql_through_a_tunnel_still_checks_the_real_host_name(
    tls_servers, ssh_server
):
    tls = TlsSettings(mode="verify-full", ca_cert=tls_servers.ca.ca.cert)
    source = _mysql(tls_servers.mysql_url(), tls=tls, ssh=_tunnel(ssh_server))
    assert _check_mysql(source).startswith("TLS")
    assert ssh_server.channels_opened >= 1


def test_tunnel_learns_the_host_key_only_when_allowed(tls_servers, ssh_server):
    url = tls_servers.postgres_url()
    unknown = _tunnel(ssh_server, host_key=None)
    refused = PostgresDataSource(
        ConnectionSettings(url=url, ssh=unknown), connect_timeout_seconds=5
    )
    with pytest.raises(QueryExecutionError, match="no saved host key"):
        refused.check()
    refused.close()

    learner = PostgresDataSource(
        ConnectionSettings(url=url, ssh=unknown),
        connect_timeout_seconds=5,
        learn_ssh_host_key=True,
    )
    learner.check()
    assert learner.learned_ssh_host_key == ssh_server.host_key_line
    learner.close()


def test_tunnel_refuses_a_changed_host_key(tls_servers, ssh_server):
    impostor = paramiko.Ed25519Key.from_private_key(
        __import__("io").StringIO(generate_openssh_key())
    )
    saved = f"{impostor.get_name()} {impostor.get_base64()}"
    source = _postgres(
        tls_servers.postgres_url(), ssh=_tunnel(ssh_server, host_key=saved)
    )
    with pytest.raises(QueryExecutionError, match="different host key"):
        source.check()
    source.close()


def test_tunnel_signs_in_with_an_encrypted_private_key(tls_servers):
    pem = generate_openssh_key(passphrase="open sesame")
    key = paramiko.Ed25519Key.from_private_key(
        __import__("io").StringIO(pem), password="open sesame"
    )
    server = SshServer(password=None, client_key=key)
    try:
        ok = _tunnel(server, password=None, private_key=pem, passphrase="open sesame")
        assert _check_pg(_postgres(tls_servers.postgres_url(), ssh=ok)) is True

        no_passphrase = _tunnel(server, password=None, private_key=pem)
        with pytest.raises(QueryExecutionError, match="passphrase"):
            _check_pg(_postgres(tls_servers.postgres_url(), ssh=no_passphrase))

        wrong = _tunnel(server, password=None, private_key=pem, passphrase="not it")
        with pytest.raises(QueryExecutionError, match="passphrase is wrong"):
            _check_pg(_postgres(tls_servers.postgres_url(), ssh=wrong))

        other_key = _tunnel(server, password=None, private_key=generate_openssh_key())
        with pytest.raises(QueryExecutionError, match="SSH sign-in"):
            _check_pg(_postgres(tls_servers.postgres_url(), ssh=other_key))
    finally:
        server.close()


def test_tunnel_reports_a_wrong_password(tls_servers, ssh_server):
    source = _postgres(
        tls_servers.postgres_url(), ssh=_tunnel(ssh_server, password="wrong")
    )
    with pytest.raises(QueryExecutionError, match="SSH sign-in .* failed"):
        source.check()
    source.close()


def test_tunnel_reports_when_forwarding_is_not_allowed(tls_servers, ssh_server):
    ssh_server.allow_forwarding = False
    source = _postgres(tls_servers.postgres_url(), ssh=_tunnel(ssh_server))
    with pytest.raises(QueryExecutionError, match="AllowTcpForwarding"):
        source.check()
    source.close()


def test_every_refused_connection_learns_the_reason(ssh_server):
    """Refused at the same moment: paramiko tells only one of them why."""
    ssh_server.allow_forwarding = False
    tunnel = Tunnel(_tunnel(ssh_server), "localhost", 5432)

    def refused(port: int) -> str:
        with pytest.raises(QueryExecutionError) as error:
            tunnel._open_channel(("127.0.0.1", port))
        return str(error.value)

    with ThreadPoolExecutor(8) as pool:
        reasons = list(pool.map(refused, range(1, 401)))

    assert [r for r in reasons if "AllowTcpForwarding" not in r] == []


def test_a_slow_ssh_server_is_not_asked_again(ssh_server, monkeypatch):
    calls = []

    def slow(*args, **kwargs):
        calls.append(args)
        raise paramiko.SSHException("Timeout opening channel.")

    monkeypatch.setattr(paramiko.Transport, "open_channel", slow)
    tunnel = Tunnel(_tunnel(ssh_server), "localhost", 5432)

    with pytest.raises(QueryExecutionError, match="Timeout opening channel"):
        tunnel._open_channel(("127.0.0.1", 1))
    assert len(calls) == 1


def test_tunnel_reports_an_unreachable_database(ssh_server):
    source = _postgres("postgresql://u:p@localhost:1/db", ssh=_tunnel(ssh_server))
    with pytest.raises(QueryExecutionError, match="could not reach the database"):
        source.check()
    source.close()


def test_tunnel_reports_an_unreachable_ssh_server(tls_servers):
    closed = SshTunnel(host="127.0.0.1", port=1, user="u", password="p", host_key=None)
    source = PostgresDataSource(
        ConnectionSettings(url=tls_servers.postgres_url(), ssh=closed),
        connect_timeout_seconds=3,
        learn_ssh_host_key=True,
    )
    with pytest.raises(QueryExecutionError, match="Could not reach the SSH server"):
        source.check()
    source.close()


def test_tunnel_reconnects_after_the_bastion_drops(tls_servers, ssh_server):
    tls = TlsSettings(mode="require")
    source = _postgres(tls_servers.postgres_url(), tls=tls, ssh=_tunnel(ssh_server))
    try:
        assert source.execute("SELECT 1").rows == [[1]]
        ssh_server.drop_connections()
        # The pooled connection died with the SSH session; the next query
        # gets a fresh one through a new SSH connection.
        assert source.execute("SELECT 2").rows == [[2]]
    finally:
        source.close()


def test_tunnel_listens_only_on_loopback(tls_servers, ssh_server):
    source = _postgres(tls_servers.postgres_url(), ssh=_tunnel(ssh_server))
    try:
        source.check()
        assert source._connection.tunnel._server.getsockname()[0] == "127.0.0.1"
    finally:
        source.close()
    assert source._connection.tunnel._server is None


@pytest.mark.skipif(os.name != "posix", reason="POSIX permissions")
def test_closed_tunnel_cannot_be_reused(tls_servers, ssh_server):
    source = _postgres(tls_servers.postgres_url(), ssh=_tunnel(ssh_server))
    source.close()
    with pytest.raises(QueryExecutionError, match="closed"):
        source._connection.tunnel.check_remote()
