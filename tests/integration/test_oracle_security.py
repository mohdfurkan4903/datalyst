"""Oracle over TLS and through an SSH tunnel. TLS ends at ``TlsFront``, in
front of the real server."""

import socket
import ssl
from urllib.parse import urlsplit

import pytest

from datalyst.connectors.connection import ConnectionSettings, SshTunnel, TlsSettings
from datalyst.connectors.oracle import OracleDataSource
from datalyst.core.exceptions import QueryExecutionError
from tests.certs import make_ca
from tests.integration.tls_front import TlsFront
from tests.ssh_server import SshServer

pytestmark = pytest.mark.integration


@pytest.fixture(scope="module")
def ca():
    return make_ca(key_type="rsa")


def _front(oracle_shop, ca, **options):
    host, port = oracle_shop.server.split("/")[0].split(":")
    return TlsFront(ca, (host, int(port)), **options)


@pytest.fixture
def front(oracle_shop, ca):
    server = _front(oracle_shop, ca)
    yield server
    server.close()


@pytest.fixture
def ssh_server():
    server = SshServer()
    yield server
    server.close()


def _url(shop, port: int, host: str = "localhost") -> str:
    parts = urlsplit(shop.url())
    return parts._replace(
        netloc=f"{parts.username}:{parts.password}@{host}:{port}"
    ).geturl()


def _works(url: str, **parts) -> bool:
    source = OracleDataSource(
        ConnectionSettings(url=url, **parts), connect_timeout_seconds=5
    )
    try:
        source.check()
        return source.execute("SELECT 1 FROM dual").rows == [[1]]
    finally:
        source.close()


def test_verify_full_checks_the_ca_and_the_host_name(oracle_shop, front, ca):
    tls = TlsSettings(mode="verify-full", ca_cert=ca.ca.cert)
    assert _works(_url(oracle_shop, front.port), tls=tls)
    assert front.handshakes >= 1
    with pytest.raises(QueryExecutionError, match="not for this host name"):
        _works(_url(oracle_shop, front.port, "127.0.0.1"), tls=tls)


def test_the_other_modes(oracle_shop, front, ca):
    by_address = _url(oracle_shop, front.port, "127.0.0.1")
    assert _works(by_address, tls=TlsSettings(mode="verify-ca", ca_cert=ca.ca.cert))
    assert _works(by_address, tls=TlsSettings(mode="require"))
    # A CA alone is enough to mean "check it".
    with pytest.raises(QueryExecutionError, match="not for this host name"):
        _works(by_address, tls=TlsSettings(ca_cert=ca.ca.cert))


def test_an_unknown_ca_is_not_trusted(oracle_shop, front):
    url = _url(oracle_shop, front.port)
    other = make_ca(key_type="rsa")
    for tls in (
        TlsSettings(mode="verify-full"),
        TlsSettings(mode="verify-ca", ca_cert=other.ca.cert),
    ):
        with pytest.raises(QueryExecutionError, match="not trusted"):
            _works(url, tls=tls)
    with pytest.raises(QueryExecutionError, match="not trusted"):
        _works(url + "?protocol=tcps")


def test_a_client_certificate_is_presented(oracle_shop, ca):
    server = _front(oracle_shop, ca, ask_client=True)
    try:
        url = _url(oracle_shop, server.port)
        tls = TlsSettings(
            mode="verify-full",
            ca_cert=ca.ca.cert,
            client_cert=ca.client.cert,
            client_key=ca.client.key,
        )
        assert _works(url, tls=tls)
        assert ca.client_user in server.clients
        with pytest.raises(QueryExecutionError):
            _works(url, tls=TlsSettings(mode="verify-full", ca_cert=ca.ca.cert))
    finally:
        server.close()


def test_the_wrong_port_for_tls_is_explained(oracle_shop, front):
    plain = int(oracle_shop.server.split("/")[0].split(":")[1])
    with pytest.raises(QueryExecutionError, match="2484"):
        _works(_url(oracle_shop, plain), tls=TlsSettings(mode="require"))
    with pytest.raises(QueryExecutionError, match="needs TLS"):
        _works(_url(oracle_shop, front.port))


def _tunnel(server: SshServer, **overrides) -> SshTunnel:
    fields = {
        "host": "127.0.0.1",
        "port": server.port,
        "user": server.user,
        "password": server.password,
        "host_key": server.host_key_line,
    }
    return SshTunnel(**{**fields, **overrides})


def test_through_a_tunnel_the_real_host_name_is_checked(
    oracle_shop, front, ca, ssh_server
):
    assert _works(oracle_shop.url(), ssh=_tunnel(ssh_server))
    tls = TlsSettings(mode="verify-full", ca_cert=ca.ca.cert)
    assert _works(_url(oracle_shop, front.port), tls=tls, ssh=_tunnel(ssh_server))
    assert ssh_server.channels_opened >= 2
    with pytest.raises(QueryExecutionError, match="not for this host name"):
        _works(
            _url(oracle_shop, front.port, "127.0.0.1"),
            tls=tls,
            ssh=_tunnel(ssh_server),
        )
    with pytest.raises(QueryExecutionError, match="no saved host key"):
        _works(oracle_shop.url(), ssh=_tunnel(ssh_server, host_key=None))


def test_a_certificate_is_checked_again_on_a_second_handshake(ca):
    # Oracle's listener may pass a connection to a server process, which
    # starts TLS again on it with the same context.
    source = OracleDataSource(
        ConnectionSettings(
            url="oracle://u:p@localhost/x",
            tls=TlsSettings(mode="verify-full", ca_cert=ca.ca.cert),
        )
    )
    context = source._connection.tls
    context.check_hostname = False  # as the driver does
    context.verify_mode = ssl.CERT_NONE
    with pytest.raises(OSError):  # not connected; the settings come first
        context.wrap_socket(socket.socket(), server_side=False).do_handshake()
    assert context.check_hostname and context.verify_mode == ssl.CERT_REQUIRED
