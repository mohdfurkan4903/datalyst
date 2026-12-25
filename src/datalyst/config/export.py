import re
from typing import Any
from urllib.parse import urlsplit, urlunsplit

from datalyst.config.boot import BootSettings
from datalyst.config.option_definition import Option, plain_value
from datalyst.config.options.all_options import OPTIONS, SECTIONS
from datalyst.config.resolving import Resolved, Source
from datalyst.core.exceptions import ConfigurationError

HIDDEN = "< hidden >"
# Texts that mean the same in a .env file with and without quotes.
NEEDS_NO_QUOTES = re.compile(r"[\w.,:/@%+=-]*")


def export_ini(
    resolved: Resolved,
    *,
    section: str | None = None,
    include_descriptions: bool = True,
    include_sources: bool = False,
    include_secrets: bool = False,
    boot: BootSettings | None = None,
) -> str:
    """Render settings as INI-style text.

    One ``key = value`` line per option, grouped under ``[section]`` headers.
    """
    blocks: list[list[str]] = []
    if boot is not None and section in (None, "core"):
        about = ["# Set with the DATALYST_METASTORE_URL environment variable."]
        blocks.append(
            [
                "[core]",
                *(about if include_descriptions else []),
                _metastore_line(boot, include_sources, include_secrets),
            ]
        )
    for name in SECTIONS:
        if section in (None, name):
            blocks.append(
                _section_lines(
                    name,
                    resolved,
                    include_descriptions=include_descriptions,
                    include_sources=include_sources,
                    include_secrets=include_secrets,
                )
            )
    if section is not None and not blocks:
        raise ConfigurationError(f"Unknown section '{section}'.")
    return "\n\n".join("\n".join(lines) for lines in blocks).rstrip() + "\n"


def _section_lines(
    section: str,
    resolved: Resolved,
    *,
    include_descriptions: bool,
    include_sources: bool,
    include_secrets: bool,
) -> list[str]:
    lines = [f"[{section}]"]
    if include_descriptions:
        lines.append(f"# {SECTIONS[section]}")
    for item in OPTIONS:
        if item.section != section:
            continue
        if include_descriptions:
            lines.append(f"# {item.description}")
            lines.append(f"# Environment variable: {item.env_var}")
        lines.append(_option_line(item, resolved, include_sources, include_secrets))
    return lines


def _metastore_line(
    boot: BootSettings, include_source: bool, include_password: bool
) -> str:
    url = boot.metastore_url
    shown = _hide_password(url) if url and not include_password else _as_text(url)
    source = " # source: env" if include_source else ""
    return f"metastore_url = {shown}{source}"


def _option_line(
    item: Option, resolved: Resolved, include_source: bool, include_secret: bool
) -> str:
    value = plain_value(resolved.settings, item)
    must_hide = item.secret and value and not include_secret
    shown = HIDDEN if must_hide else _as_text(value)
    source = f" # source: {resolved.sources[item.name]}" if include_source else ""
    return f"{item.key} = {shown}{source}"


def export_env(resolved: Resolved, *, include_secrets: bool = False) -> str:
    """Render the non-default settings as environment variables (a .env file)."""
    lines = [
        "# Datalyst settings that differ from the defaults.",
        "# Setting any of these as an environment variable pins it and locks it in the UI.",
    ]
    for item in OPTIONS:
        if resolved.sources[item.name] == Source.DEFAULT:
            continue
        if item.secret and not include_secrets:
            lines.append(f"# {item.env_var}=  (secret, not exported)")
            continue
        value = plain_value(resolved.settings, item)
        lines.append(f"{item.env_var}={_quoted_if_needed(_as_text(value))}")
    return "\n".join(lines) + "\n"


def _as_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def _quoted_if_needed(text: str) -> str:
    if NEEDS_NO_QUOTES.fullmatch(text):
        return text
    escaped = text.replace("\\", "\\\\").replace("'", "\\'")
    return f"'{escaped}'"


def _hide_password(url: str) -> str:
    try:
        parts = urlsplit(url)
        password = parts.password
    except ValueError:
        return HIDDEN
    after_address = url.replace(parts.netloc, "", 1)
    if "@" in after_address or re.search(r"password\s*=", after_address):
        # Written in a way that hides where the password is.
        return HIDDEN
    if password is None:
        return url
    address = parts.netloc.replace(f":{password}@", ":***@", 1)
    return urlunsplit(parts._replace(netloc=address))
