import ipaddress

from cryptography import x509
from cryptography.x509.oid import NameOID


def matches_hostname(certificate: x509.Certificate, host: str) -> bool:
    """RFC 6125 matching: subjectAltName DNS names (a wildcard only as the whole
    left-most label) and IP addresses; the common name only for a certificate
    without DNS names, as SQL Server's own drivers allow."""
    host = host.rstrip(".").lower()
    alternative_names = _alternative_names(certificate)
    address = _ip_address(host)
    if address is not None:
        return address in alternative_names.get_values_for_type(x509.IPAddress)
    dns_names = alternative_names.get_values_for_type(x509.DNSName)
    return any(
        _matches_dns_name(name, host)
        for name in dns_names or _common_names(certificate)
    )


def _alternative_names(certificate: x509.Certificate) -> x509.SubjectAlternativeName:
    try:
        return certificate.extensions.get_extension_for_class(
            x509.SubjectAlternativeName
        ).value
    except x509.ExtensionNotFound:
        return x509.SubjectAlternativeName([])


def _common_names(certificate: x509.Certificate) -> list[str]:
    attributes = certificate.subject.get_attributes_for_oid(NameOID.COMMON_NAME)
    return [str(attribute.value) for attribute in attributes]


def _ip_address(host: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    try:
        return ipaddress.ip_address(host.strip("[]"))
    except ValueError:
        return None


def _matches_dns_name(name: str, host: str) -> bool:
    name = name.rstrip(".").lower()
    if not name.startswith("*."):
        return name != "" and "*" not in name and name == host
    parent_domain = name.removeprefix("*.")
    first_label, _, rest_of_host = host.partition(".")
    # One whole label, and never a bare top-level or public-suffix-like name.
    return first_label != "" and rest_of_host == parent_domain and "." in parent_domain
