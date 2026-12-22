"""SQL Server TLS modes and SSH tunnels against a real server that forces
encryption (``sqlserver_tls``), and the paramiko SSH server from
``tests/ssh_server.py``."""

import pytest

from datalyst.connectors.connection import ConnectionSettings, SshTunnel, TlsSettings
from datalyst.connectors.sqlserver import SqlServerDataSource
from datalyst.core.exceptions import ConfigurationError, QueryExecutionError
from tests.certs import make_ca
from tests.ssh_server import SshServer

pytestmark = pytest.mark.integration

ENCRYPTED = (
    "SELECT encrypt_option FROM sys.dm_exec_connections WHERE session_id = @@SPID"
)


def _encrypted(url: str, learn: bool = False, **parts) -> str:
    source = SqlServerDataSource(
        ConnectionSettings(url=url, **parts),
        connect_timeout_seconds=5,
        learn_ssh_host_key=learn,
    )
    try:
        source.check()
        return source.execute(ENCRYPTED).rows[0][0]
    finally:
        source.close()


def _tls(server, mode: str, with_ca: bool = True) -> TlsSettings:
    return TlsSettings(mode=mode, ca_cert=server.ca.ca.cert if with_ca else None)


def test_verify_full_checks_the_ca_and_the_host_name(sqlserver_tls):
    assert (
        _encrypted(sqlserver_tls.url(), tls=_tls(sqlserver_tls, "verify-full"))
        == "TRUE"
    )
    with pytest.raises(QueryExecutionError, match="not for '127.0.0.1'"):
        _encrypted(
            sqlserver_tls.url("127.0.0.1"), tls=_tls(sqlserver_tls, "verify-full")
        )


def test_verify_ca_ignores_the_host_name(sqlserver_tls):
    assert (
        _encrypted(sqlserver_tls.url("127.0.0.1"), tls=_tls(sqlserver_tls, "verify-ca"))
        == "TRUE"
    )


def test_verify_without_the_right_ca_is_not_trusted(sqlserver_tls):
    with pytest.raises(QueryExecutionError, match="not trusted"):
        _encrypted(sqlserver_tls.url(), tls=_tls(sqlserver_tls, "verify-full", False))
    other = make_ca(key_type="rsa")
    with pytest.raises(QueryExecutionError, match="not trusted"):
        _encrypted(
            sqlserver_tls.url(),
            tls=TlsSettings(mode="verify-ca", ca_cert=other.ca.cert),
        )


def test_require_and_default_encrypt_without_checking(sqlserver_tls):
    assert (
        _encrypted(sqlserver_tls.url("127.0.0.1"), tls=TlsSettings(mode="require"))
        == "TRUE"
    )
    assert _encrypted(sqlserver_tls.url("127.0.0.1")) == "TRUE"


def test_disable_is_refused_by_a_server_that_forces_encryption(sqlserver_tls):
    with pytest.raises(QueryExecutionError, match="(?i)encrypt"):
        _encrypted(sqlserver_tls.url(), tls=TlsSettings(mode="disable"))


def test_odbc_style_options_in_the_address(sqlserver_tls):
    ca = _tls(sqlserver_tls, "verify-full").ca_cert
    # Encrypt=yes verifies, as Microsoft's drivers do since ODBC 18.
    with pytest.raises(QueryExecutionError, match="not trusted"):
        _encrypted(sqlserver_tls.url(query="Encrypt=yes"))
    assert (
        _encrypted(sqlserver_tls.url(query="Encrypt=yes"), tls=TlsSettings(ca_cert=ca))
        == "TRUE"
    )
    assert (
        _encrypted(sqlserver_tls.url(query="Encrypt=yes&TrustServerCertificate=yes"))
        == "TRUE"
    )
    # Connecting by address, checking the certificate's name.
    assert (
        _encrypted(
            sqlserver_tls.url("127.0.0.1", "HostNameInCertificate=localhost"),
            tls=_tls(sqlserver_tls, "verify-full"),
        )
        == "TRUE"
    )
    with pytest.raises(ConfigurationError, match="strict"):
        _encrypted(sqlserver_tls.url(query="Encrypt=strict"))


@pytest.fixture
def ssh_server():
    server = SshServer()
    yield server
    server.close()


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


def test_through_a_tunnel_the_real_host_name_is_checked(sqlserver_tls, ssh_server):
    assert (
        _encrypted(
            sqlserver_tls.url(),
            tls=_tls(sqlserver_tls, "verify-full"),
            ssh=_tunnel(ssh_server),
        )
        == "TRUE"
    )
    assert ssh_server.channels_opened >= 1


def test_tunnel_learns_the_host_key_only_when_allowed(sqlserver_tls, ssh_server):
    unknown = _tunnel(ssh_server, host_key=None)
    with pytest.raises(QueryExecutionError, match="no saved host key"):
        _encrypted(sqlserver_tls.url(), ssh=unknown)

    source = SqlServerDataSource(
        ConnectionSettings(url=sqlserver_tls.url(), ssh=unknown),
        connect_timeout_seconds=5,
        learn_ssh_host_key=True,
    )
    try:
        source.check()
        assert source.learned_ssh_host_key == ssh_server.host_key_line
    finally:
        source.close()


def test_tunnel_needs_a_port_for_a_named_instance(sqlserver_tls, ssh_server):
    url = sqlserver_tls.url().replace(f":{sqlserver_tls.port}", "") + "?instance=X"
    with pytest.raises(ConfigurationError, match="port"):
        SqlServerDataSource(ConnectionSettings(url=url, ssh=_tunnel(ssh_server)))


def test_tunnel_reports_an_unreachable_database(ssh_server):
    with pytest.raises(QueryExecutionError):
        _encrypted("sqlserver://sa:x@127.0.0.1:1/master", ssh=_tunnel(ssh_server))
