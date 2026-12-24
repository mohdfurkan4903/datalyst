import os
import ssl
from collections.abc import Callable, Iterator

from OpenSSL import SSL, crypto

from datalyst.core.exceptions import ConfigurationError

PEM_BEGIN = "-----BEGIN CERTIFICATE-----"
PEM_END = "-----END CERTIFICATE-----"


def trust_uploaded_authorities(context: SSL.Context, pem: str) -> None:
    certificates = list(_read_certificates(pem))
    if not certificates:
        raise ConfigurationError("The CA certificate is not a PEM certificate.")
    store = context.get_cert_store()
    for certificate in certificates:
        store.add_cert(certificate)


def trust_system_authorities(context: SSL.Context) -> None:
    """The operating system's trusted CAs. pyOpenSSL's bundled OpenSSL may not
    know where they are, so use the paths Python's own ssl module uses, then
    certifi's bundle."""
    paths = ssl.get_default_verify_paths()
    file = _first_existing(
        os.path.isfile,
        [os.environ.get("SSL_CERT_FILE"), paths.cafile, paths.openssl_cafile],
    )
    folder = _first_existing(
        os.path.isdir,
        [os.environ.get("SSL_CERT_DIR"), paths.capath, paths.openssl_capath],
    )
    if file:
        context.load_verify_locations(file)
    if folder:
        context.load_verify_locations(None, folder)
    if not file and not folder:
        context.load_verify_locations(_certifi_file())


def _read_certificates(pem: str) -> Iterator[crypto.X509]:
    for block in pem.split(PEM_END)[:-1]:
        text = block[block.find(PEM_BEGIN) :] + PEM_END
        try:
            yield crypto.load_certificate(crypto.FILETYPE_PEM, text.encode())
        except crypto.Error as e:
            raise ConfigurationError(
                "The CA certificate could not be read as PEM."
            ) from e


def _first_existing(
    exists: Callable[[str], bool], paths: list[str | None]
) -> str | None:
    return next((path for path in paths if path and exists(path)), None)


def _certifi_file() -> str:
    try:
        import certifi
    except ImportError as e:
        raise ConfigurationError(
            "No trusted CA certificates found on this server: upload the "
            "database's CA certificate."
        ) from e
    return certifi.where()
