import pytest
from starlette.requests import Request

from datalyst.api.caller_address import UNKNOWN, caller_address


@pytest.mark.parametrize(
    ("forwarded", "peer", "address"),
    [
        (None, "203.0.113.5", "203.0.113.5"),
        ("198.51.100.7", "10.0.0.2", "198.51.100.7"),
        ("made-up, 198.51.100.7", "10.0.0.2", "198.51.100.7"),
        ("nonsense", "10.0.0.2", "10.0.0.2"),
        ("::ffff:198.51.100.7", "10.0.0.2", "198.51.100.7"),
        ("2001:db8:1:2:3:4:5:6", "10.0.0.2", "2001:db8:1:2::/64"),
        (None, "testclient", UNKNOWN),
    ],
)
def test_the_last_address_counts(forwarded, peer, address):
    headers = [(b"x-forwarded-for", forwarded.encode())] if forwarded else []
    scope = {"type": "http", "headers": headers, "client": (peer, 1)}
    assert caller_address(Request(scope)) == address
