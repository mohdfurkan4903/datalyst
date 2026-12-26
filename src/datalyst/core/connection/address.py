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
DEFAULT_PORTS = {
    "postgresql": 5432,
    "postgres": 5432,
    "mysql": 3306,
    "mariadb": 3306,
    "sqlserver": 1433,
    "mssql": 1433,
    "oracle": 1521,
    "mongodb": 27017,
}


def check_address(url: str) -> None:
    """Says what is wrong with an address, without repeating any of it: the wrong
    part may be a piece of the password."""
    try:
        parts = urlsplit(url)
        host_list(url)
        # A / in the password ends the part with the host.
        is_readable = "@" in parts.netloc or "@" not in parts.path or not parts.netloc
    except ValueError:
        is_readable = False
    if not is_readable:
        raise ValueError(
            "The address can't be read. The port must be a number up to 65535. In "
            "the user name and password, write / as %2F, ? as %3F, # as %23, @ as "
            "%40 and : as %3A."
        )


def host_list(url: str) -> list[tuple[str, int | None]]:
    """The hosts in an address: MongoDB takes several, separated by commas."""
    hosts = []
    for host in urlsplit(url).netloc.rpartition("@")[2].split(","):
        parts = urlsplit(f"//{host}")
        hosts.append((parts.hostname or "localhost", parts.port))
    return hosts


def servers(url: str) -> set[tuple[str, int | None]]:
    """The hosts in an address, with the port they have when none is given."""
    default = DEFAULT_PORTS.get(urlsplit(url).scheme.lower().split("+")[0])
    return {(host, port or default) for host, port in host_list(url)}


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
