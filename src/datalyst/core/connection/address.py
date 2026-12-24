"""Database addresses: ``postgresql://user:password@host:5432/db?option=value``."""

from urllib.parse import parse_qsl, quote, unquote, urlencode, urlsplit, urlunsplit

# libpq and others allow ?password=... in an address.
SECRET_OPTIONS = frozenset(
    {
        "password",
        "sslpassword",
        "ssl-key-password",
        # MongoDB
        "tlscertificatekeyfilepassword",
        "authmechanismproperties",  # may hold an AWS session token
        "proxypassword",
    }
)
MASK = "********"


def host_list(url: str) -> list[tuple[str, int | None]]:
    """The hosts in an address: MongoDB takes several, separated by commas."""
    hosts = []
    for host in urlsplit(url).netloc.rpartition("@")[2].split(","):
        parts = urlsplit(f"//{host}")
        hosts.append((parts.hostname or "localhost", parts.port))
    return hosts


def with_password(url: str, password: str | None) -> str:
    """The address with its password replaced (or removed when None)."""
    parts = urlsplit(url)
    if not parts.username:
        if password:
            raise ValueError("A password needs a user name in the address.")
        return url
    host = parts.netloc.rpartition("@")[2]
    user = quote(unquote(parts.username), safe="")
    sign_in = f"{user}:{quote(password, safe='')}" if password else user
    return urlunsplit(parts._replace(netloc=f"{sign_in}@{host}"))


def has_password(url: str) -> bool:
    parts = urlsplit(url)
    return bool(parts.password) or any(
        _is_secret(name) for name, _ in parse_qsl(parts.query)
    )


def masked_options(url: str) -> str:
    """The options of an address, safe to show."""
    options = [
        (name, MASK if _is_secret(name) else value) for name, value in _options(url)
    ]
    return urlencode(options, safe="*")


def unmask_options(url: str, stored_url: str) -> str:
    """Puts stored secrets back where an edit sent them masked."""
    parts = urlsplit(url)
    if MASK not in parts.query:
        return url
    stored = {name.lower(): value for name, value in _options(stored_url)}
    options = [
        (name, stored.get(name.lower(), "") if value == MASK else value)
        for name, value in _options(url)
    ]
    return urlunsplit(parts._replace(query=urlencode(options)))


def _options(url: str) -> list[tuple[str, str]]:
    return parse_qsl(urlsplit(url).query, keep_blank_values=True)


def _is_secret(option_name: str) -> bool:
    return option_name.lower() in SECRET_OPTIONS
