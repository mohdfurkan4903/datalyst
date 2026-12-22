"""Which SQLite files on the server a source may open."""

from pathlib import Path
from urllib.parse import unquote, urlsplit

from datalyst.core.exceptions import ConfigurationError

SCHEME = "sqlite"
HOW = "Use sqlite:///shop.db, with the path inside the server's SQLite folder."


def allowed_file(url: str, folder: str | None) -> Path:
    """The file a ``sqlite:///path`` address names, always inside ``folder``.

    The folder comes from the server's environment, not the Settings page, so
    signing in to Datalyst as an admin is not enough to read other files on
    the server."""
    if not folder:
        raise ConfigurationError(
            "SQLite files on the server are turned off. Upload the file instead, or "
            "set DATALYST_SQLITE_DIR on the server to the folder that holds them."
        )
    parts = urlsplit(url)
    path = unquote(parts.path).lstrip("/")
    if parts.netloc:
        raise ConfigurationError(f"A SQLite address has three slashes. {HOW}")
    if parts.query or parts.fragment:
        raise ConfigurationError(f"A SQLite address takes no options. {HOW}")
    if not path or "\x00" in path:
        raise ConfigurationError(f"Name the SQLite file. {HOW}")
    root = Path(folder).expanduser().resolve()
    # Resolving follows links, so a link can't lead out of the folder either.
    found = (root / path).resolve()
    if not found.is_relative_to(root) or found == root:
        raise ConfigurationError(f"The file must be in the server's folder. {HOW}")
    return found
