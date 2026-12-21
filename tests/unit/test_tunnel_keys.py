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
