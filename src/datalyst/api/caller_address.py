"""Where a request comes from, for counting wrong passwords."""

from ipaddress import IPv6Address, ip_address, ip_network
from typing import Annotated

from fastapi import Depends, Request

UNKNOWN = "unknown"
ONE_HOME = 64  # bits: whoever has one IPv6 address can use all that share them


def caller_address(request: Request) -> str:
    """The last address in ``X-Forwarded-For`` is what our own proxy, or the web app,
    saw. The ones before it are whatever the caller wrote."""
    forwarded = request.headers.get("x-forwarded-for", "").split(",")[-1]
    peer = request.client.host if request.client else ""
    return _normal(forwarded) or _normal(peer) or UNKNOWN


def _normal(text: str) -> str | None:
    try:
        address = ip_address(text.strip().split("%")[0])
    except ValueError:
        return None
    if not isinstance(address, IPv6Address):
        return str(address)
    if address.ipv4_mapped:
        return str(address.ipv4_mapped)
    return str(ip_network((address, ONE_HOME), strict=False))


CallerAddress = Annotated[str, Depends(caller_address)]
