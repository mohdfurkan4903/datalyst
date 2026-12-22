"""ClickHouse over HTTPS, with client certificates, and through SSH tunnels."""

import pytest

from datalyst.connectors.clickhouse import ClickHouseDataSource
from datalyst.connectors.connection import ConnectionSettings, SshTunnel, TlsSettings
from datalyst.core.exceptions import QueryExecutionError
from tests.certs import make_ca
from tests.integration.clickhouse_tls import clickhouse_tls  # noqa: F401
from tests.ssh_server import SshServer

pytestmark = pytest.mark.integration


@pytest.fixture
def server(clickhouse_tls):  # noqa: F811
    return clickhouse_tls


@pytest.fixture
def ssh_server():
    server = SshServer()
    yield server
    server.close()


def _works(url: str, **parts) -> bool:
    with ClickHouseDataSource(
        ConnectionSettings(url=url, **parts), connect_timeout_seconds=5
    ) as source:
        source.check()
        return source.execute("SELECT 1").rows == [[1]]


def test_verify_full_checks_the_ca_and_the_host_name(server):
    ca = server.ca.ca.cert
    for tls in (
        TlsSettings(mode="verify-full", ca_cert=ca),
        TlsSettings(ca_cert=ca),  # a CA alone means "check it"
    ):
        assert _works(server.url(), tls=tls)
        with pytest.raises(QueryExecutionError, match="not for this host name"):
            _works(server.url("127.0.0.1"), tls=tls)


def test_the_other_modes(server):
    url = server.url("127.0.0.1")
    assert _works(url, tls=TlsSettings(mode="verify-ca", ca_cert=server.ca.ca.cert))
    assert _works(url, tls=TlsSettings(mode="require"))
    assert _works(server.url("127.0.0.1", "sslmode=require"))


def test_an_unknown_ca_is_not_trusted(server):
    other = make_ca().ca.cert
    for query, tls in (
        ("secure=true", None),
        ("", TlsSettings(mode="verify-full")),
        ("", TlsSettings(mode="verify-ca", ca_cert=other)),
    ):
        with pytest.raises(QueryExecutionError, match="not trusted"):
            _works(server.url(query=query), tls=tls)


def test_a_client_certificate_signs_in(server):
    ca = server.ca
    url = server.url(auth=ca.client_user)
    tls = {"mode": "verify-full", "ca_cert": ca.ca.cert}
    mine = {"client_cert": ca.client.cert, "client_key": ca.client.key}
    assert _works(url, tls=TlsSettings(**tls, **mine))
    with pytest.raises(QueryExecutionError, match="Login failed"):
        _works(url, tls=TlsSettings(**tls))
    # Issued by someone else for the same name.
    forged = make_ca().client
    with pytest.raises(QueryExecutionError):
        _works(
            url,
            tls=TlsSettings(**tls, client_cert=forged.cert, client_key=forged.key),
        )
    # With a password, that signs in; the certificate is only presented.
    assert _works(server.url(), tls=TlsSettings(**tls, **mine))


def test_the_wrong_port_is_explained(server):
    plain = server.url().replace(f":{server.port}/", f":{server.plain_port}/")
    assert _works(plain)
    with pytest.raises(QueryExecutionError, match="usually 8443"):
        _works(plain, tls=TlsSettings(mode="require"))
    with pytest.raises(QueryExecutionError, match="needs TLS"):
        _works(server.url())


def _tunnel(server: SshServer, **overrides) -> SshTunnel:
    fields = {
        "host": "127.0.0.1",
        "port": server.port,
        "user": server.user,
        "password": server.password,
        "host_key": server.host_key_line,
    }
    return SshTunnel(**{**fields, **overrides})


def test_through_a_tunnel_the_real_host_name_is_checked(server, ssh_server):
    ssh = _tunnel(ssh_server)
    tls = TlsSettings(mode="verify-full", ca_cert=server.ca.ca.cert)
    plain = server.url().replace(f":{server.port}/", f":{server.plain_port}/")
    assert _works(plain, ssh=ssh)
    assert _works(server.url(), tls=tls, ssh=ssh)
    assert ssh_server.channels_opened >= 2
    with pytest.raises(QueryExecutionError, match="not for this host name"):
        _works(server.url("127.0.0.1"), tls=tls, ssh=ssh)
    with pytest.raises(QueryExecutionError, match="no saved host key"):
        _works(plain, ssh=_tunnel(ssh_server, host_key=None))
