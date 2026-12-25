import pytest

from datalyst.connectors.pem_files import PemFiles
from datalyst.connectors.postgres import tls
from datalyst.connectors.postgres.address import Address
from datalyst.connectors.postgres.tls import tls_parameters
from datalyst.connectors.tls_errors import explain_tls_problem
from datalyst.core.connection import ConnectionSettings
from datalyst.core.exceptions import ConfigurationError


@pytest.mark.parametrize(
    ("hosts", "port"),
    [("h", 5432), ("h:5440", 5440), ("a:5441,b:5442", 5441), ("a,b:5442", 5432)],
)
def test_the_first_port_is_read(hosts, port):
    assert Address.parse(f"postgresql://u@{hosts}/db").port == port


def test_a_port_that_is_no_number_is_explained():
    with pytest.raises(ConfigurationError, match="'abc' is not a port number"):
        Address.parse("postgresql://u@h:abc/db")


@pytest.mark.parametrize(
    ("in_address", "in_settings", "used"),
    [
        (None, None, "require"),
        ("disable", None, "require"),
        ("prefer", None, "require"),
        ("verify-ca", None, "verify-ca"),
        ("verify-full", None, "verify-full"),
        ("verify-full", "prefer", "verify-full"),
        ("verify-full", "require", "require"),
        (None, "verify-full", "verify-full"),
    ],
)
def test_cloud_sign_in_is_encrypted_as_strictly_as_asked(in_address, in_settings, used):
    url = "postgresql://u@h/db" + (f"?sslmode={in_address}" if in_address else "")
    settings = ConnectionSettings(
        url=url, tls={"mode": in_settings}, cloud_auth={"provider": "aws"}
    )
    parameters = tls_parameters(settings, Address.parse(url), PemFiles())
    assert parameters["sslmode"] == used


def test_verify_ca_without_a_ca_is_explained():
    text = 'weak sslmode "verify-ca" may not be used with sslrootcert=system'
    assert "upload it, or use verify-full" in explain_tls_problem(text)


@pytest.mark.parametrize(
    ("in_address", "has_ca_file", "used"),
    [
        ("sslmode=verify-full", False, "system"),
        ("sslmode=verify-full", True, None),
        ("sslmode=verify-full&sslrootcert=/ca.pem", False, None),
        ("sslmode=require", False, None),
    ],
)
def test_verify_full_in_the_address_trusts_the_systems_cas(
    monkeypatch, tmp_path, in_address, has_ca_file, used
):
    ca_file = tmp_path / "root.crt"
    if has_ca_file:
        ca_file.touch()
    monkeypatch.setattr(tls, "DRIVERS_CA_FILE", ca_file)
    monkeypatch.delenv("PGSSLROOTCERT", raising=False)
    url = f"postgresql://u@h/db?{in_address}"
    parameters = tls_parameters(
        ConnectionSettings(url=url), Address.parse(url), PemFiles()
    )
    assert parameters.get("sslrootcert") == used
