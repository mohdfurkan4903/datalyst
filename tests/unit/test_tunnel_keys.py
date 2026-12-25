import paramiko
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec, rsa

from datalyst.connectors.tunnel import load_private_key
from datalyst.core.exceptions import QueryExecutionError
from tests.ssh_server import generate_openssh_key


def _pem(key, fmt, passphrase=None) -> str:
    encryption = (
        serialization.BestAvailableEncryption(passphrase.encode())
        if passphrase
        else serialization.NoEncryption()
    )
    return key.private_bytes(serialization.Encoding.PEM, fmt, encryption).decode()


@pytest.mark.parametrize(
    ("pem", "kind"),
    [
        (generate_openssh_key(), paramiko.Ed25519Key),
        (
            _pem(
                rsa.generate_private_key(65537, 2048),
                serialization.PrivateFormat.OpenSSH,
            ),
            paramiko.RSAKey,
        ),
        (
            _pem(
                rsa.generate_private_key(65537, 2048),
                serialization.PrivateFormat.TraditionalOpenSSL,
            ),
            paramiko.RSAKey,
        ),
        (
            _pem(
                ec.generate_private_key(ec.SECP256R1()),
                serialization.PrivateFormat.OpenSSH,
            ),
            paramiko.ECDSAKey,
        ),
    ],
)
def test_reads_common_key_types(pem, kind):
    assert isinstance(load_private_key(pem, None), kind)


def test_encrypted_key_needs_its_passphrase():
    pem = generate_openssh_key("secret")
    assert isinstance(load_private_key(pem, "secret"), paramiko.Ed25519Key)
    with pytest.raises(QueryExecutionError, match="protected by a passphrase"):
        load_private_key(pem, None)
    with pytest.raises(QueryExecutionError, match="passphrase is wrong"):
        load_private_key(pem, "wrong")


def test_encrypted_rsa_pem_key():
    pem = _pem(
        rsa.generate_private_key(65537, 2048),
        serialization.PrivateFormat.TraditionalOpenSSL,
        "secret",
    )
    assert isinstance(load_private_key(pem, "secret"), paramiko.RSAKey)
    with pytest.raises(QueryExecutionError, match="passphrase"):
        load_private_key(pem, None)


def test_something_else_is_refused():
    certificate_like = "-----BEGIN CERTIFICATE-----\nMIIB\n-----END CERTIFICATE-----\n"
    with pytest.raises(QueryExecutionError, match="not an RSA, ECDSA or Ed25519"):
        load_private_key(certificate_like, None)


@pytest.mark.parametrize("position", range(100, 380, 7))
def test_a_damaged_key_is_explained(position):
    key = generate_openssh_key()
    damaged = key[:position] + "AAAA" + key[position + 4 :]
    try:
        load_private_key(damaged, None)  # what was damaged may not matter
    except QueryExecutionError as e:
        assert "Could not read the SSH private key" in str(e)


def test_an_error_of_a_library_is_explained(monkeypatch):
    def fail(*_, **__):
        raise IndexError("index out of range")

    monkeypatch.setattr(paramiko.RSAKey, "from_private_key", fail)
    with pytest.raises(QueryExecutionError, match="damaged"):
        load_private_key("not a key", None)


def test_a_closed_tunnel_does_not_open_again():
    from datalyst.connectors.tunnel import Tunnel
    from datalyst.core.connection import SshTunnel

    settings = SshTunnel(host="127.0.0.1", port=9, user="u", password="p")
    tunnel = Tunnel(settings, "db", 5432)
    tunnel.close()
    with pytest.raises(QueryExecutionError, match="tunnel is closed"):
        tunnel.start()


def test_a_connection_that_ends_while_checking_is_explained(monkeypatch):
    from datalyst.connectors.tunnel import Tunnel
    from datalyst.connectors.tunnel.ssh_connection import SshConnection
    from datalyst.core.connection import SshTunnel

    class EndedTransport:
        def open_channel(self, *_, **__):
            raise EOFError

    monkeypatch.setattr(SshConnection, "transport", lambda self: EndedTransport())
    tunnel = Tunnel(SshTunnel(host="h", user="u", password="p"), "db", 5432)
    with pytest.raises(QueryExecutionError, match="server closed the connection"):
        tunnel.check_remote()
