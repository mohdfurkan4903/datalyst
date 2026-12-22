"""The address AI tools reach this server at, as OAuth needs it spelled out."""

import re

from starlette.types import Scope

METADATA_PATH = "/.well-known/oauth-protected-resource"
_HOST = re.compile(r"[A-Za-z0-9.-]+(:\d{1,5})?|\[[0-9A-Fa-f:.]+\](:\d{1,5})?")
_DEFAULT_PORTS = {"https": ":443", "http": ":80"}


def public_origin(scope: Scope, configured: str | None = None) -> str:
    """Scheme and host, without a trailing slash: the configured address, else
    the one this request came to. The proxy in front tells the scheme."""
    if configured:
        return configured
    headers = {name: value.decode("latin-1") for name, value in scope["headers"]}
    host = headers.get(b"host", "")
    if not _HOST.fullmatch(host):
        host = "localhost"
    forwarded = headers.get(b"x-forwarded-proto", "").split(",")[0].strip().lower()
    scheme = forwarded if forwarded in _DEFAULT_PORTS else scope.get("scheme", "http")
    return f"{scheme}://{host.lower().removesuffix(_DEFAULT_PORTS.get(scheme, ''))}"
