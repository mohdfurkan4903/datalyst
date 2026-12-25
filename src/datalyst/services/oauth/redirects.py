"""The addresses that the browser is sent back to: the app's own."""

import re
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

MAX_URI_LENGTH = 2000
LOOPBACK = {"localhost", "127.0.0.1", "::1"}
# Desktop apps that return by their own link scheme. Others must use a scheme
# with a dot, like com.example.app (RFC 8252): short unknown ones include
# system tools that a link can make run commands.
APP_SCHEMES = {
    "claude", "cursor", "goose", "lmstudio", "raycast", "vscode",
    "vscode-insiders", "warp", "windsurf", "zed",
}  # fmt: skip
_UNSAFE_CHARACTERS = frozenset(' "<>\\^`{|}#')
_SCHEME = re.compile(r"[a-z][a-z0-9+.-]*")


def is_redirect_allowed(uri: str) -> bool:
    if len(uri) > MAX_URI_LENGTH or not uri.isascii() or not uri.isprintable():
        return False
    if not _UNSAFE_CHARACTERS.isdisjoint(uri):
        return False
    try:
        parts = urlsplit(uri)
        host, _ = parts.hostname, parts.port  # each fails if it is malformed
    except ValueError:
        return False
    has_login = "@" in parts.netloc
    if parts.scheme == "https":
        return bool(host) and not has_login
    if parts.scheme == "http":
        return host in LOOPBACK and not has_login
    return _is_app_scheme(parts.scheme)


def _is_app_scheme(scheme: str) -> bool:
    if scheme in APP_SCHEMES:
        return True
    return "." in scheme and _SCHEME.fullmatch(scheme) is not None


def is_same_redirect(uri: str, registered: str) -> bool:
    """An exact match, except that an app on the user's own computer may listen
    on any port (RFC 8252)."""
    if uri == registered:
        return True
    if not is_redirect_allowed(uri):
        return False
    asked, known = urlsplit(uri), urlsplit(registered)
    return (
        asked.scheme == known.scheme == "http"
        and asked.hostname == known.hostname
        and asked.hostname in LOOPBACK
        and (asked.path, asked.query) == (known.path, known.query)
    )


def redirect_with(uri: str, **params: str | None) -> str:
    """The app's address with the response added, keeping its own query."""
    parts = urlsplit(uri)
    query = parse_qsl(parts.query, keep_blank_values=True)
    query += [(name, value) for name, value in params.items() if value is not None]
    return urlunsplit(parts._replace(query=urlencode(query)))


def describe_redirect(uri: str) -> str:
    """Where the user is sent next, in words: the one thing about an app that
    it cannot make up."""
    parts = urlsplit(uri)
    if parts.scheme not in ("http", "https"):
        return f"the app on this device that opens {parts.scheme}: links"
    if parts.hostname in LOOPBACK:
        return "an app on this computer"
    return parts.netloc
