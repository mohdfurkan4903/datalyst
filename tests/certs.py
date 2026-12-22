"""A throwaway certificate authority for TLS tests.

The server certificate names only ``localhost``, so connecting to 127.0.0.1
with host name checking fails while checking the CA alone passes.
"""

import datetime
from dataclasses import dataclass

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, rsa
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID


@dataclass(frozen=True)
class Pair:
    cert: str
    key: str


@dataclass(frozen=True)
class TestCA:
    ca: Pair
    server: Pair
    client: Pair  # for the database user named in ``client_user``
    client_user: str


def _key(key_type: str = "ec"):
    if key_type == "rsa":  # SQL Server takes only RSA certificates
        return rsa.generate_private_key(public_exponent=65537, key_size=2048)
    return ec.generate_private_key(ec.SECP256R1())


def _pem_key(key) -> str:
    return key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode()


def _pem_cert(cert: x509.Certificate) -> str:
    return cert.public_bytes(serialization.Encoding.PEM).decode()


def _name(common_name: str) -> x509.Name:
    return x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, common_name)])


def make_ca(
    client_user: str = "certuser",
    server_names: tuple[str, ...] = ("localhost",),
    key_type: str = "ec",
) -> TestCA:
    now = datetime.datetime.now(datetime.UTC)
    valid = {
        "not_valid_before": now - datetime.timedelta(minutes=5),
        "not_valid_after": now + datetime.timedelta(days=2),
    }
    ca_key = _key(key_type)
    ca_cert = (
        x509.CertificateBuilder(
            subject_name=_name("Datalyst Test CA"),
            issuer_name=_name("Datalyst Test CA"),
            public_key=ca_key.public_key(),
            serial_number=x509.random_serial_number(),
            **valid,
        )
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
        .add_extension(
            x509.KeyUsage(
                digital_signature=True,
                key_cert_sign=True,
                crl_sign=True,
                content_commitment=False,
                key_encipherment=False,
                data_encipherment=False,
                key_agreement=False,
                encipher_only=False,
                decipher_only=False,
            ),
            critical=True,
        )
        .add_extension(
            x509.SubjectKeyIdentifier.from_public_key(ca_key.public_key()),
            critical=False,
        )
        .sign(ca_key, hashes.SHA256())
    )

    def issue(common_name: str, usage, names: tuple[str, ...] = ()) -> Pair:
        key = _key(key_type)
        builder = (
            x509.CertificateBuilder(
                subject_name=_name(common_name),
                issuer_name=ca_cert.subject,
                public_key=key.public_key(),
                serial_number=x509.random_serial_number(),
                **valid,
            )
            .add_extension(
                x509.BasicConstraints(ca=False, path_length=None), critical=True
            )
            .add_extension(x509.ExtendedKeyUsage([usage]), critical=False)
            .add_extension(
                x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()),
                critical=False,
            )
        )
        if names:
            builder = builder.add_extension(
                x509.SubjectAlternativeName([x509.DNSName(n) for n in names]),
                critical=False,
            )
        return Pair(_pem_cert(builder.sign(ca_key, hashes.SHA256())), _pem_key(key))

    return TestCA(
        ca=Pair(_pem_cert(ca_cert), _pem_key(ca_key)),
        server=issue(server_names[0], ExtendedKeyUsageOID.SERVER_AUTH, server_names),
        client=issue(client_user, ExtendedKeyUsageOID.CLIENT_AUTH),
        client_user=client_user,
    )
