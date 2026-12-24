"""What an admin's changes do to the stored settings."""

from collections.abc import Iterable, Mapping
from typing import Any

from datalyst.config import Settings, Source, option, plain_value
from datalyst.core.exceptions import ConfigurationError

TRIMMED_KEYS = frozenset({"base_url", "provider", "model"})


def refuse_changes_to_environment(
    names: Iterable[str], sources: Mapping[str, Source]
) -> None:
    for name in names:
        item = option(name)
        if sources[item.name] == Source.ENVIRONMENT:
            raise ConfigurationError(
                f"{item.name} is set by the {item.env_var} environment variable "
                "and cannot be changed here."
            )


def apply_changes(
    stored: Mapping[str, Any], values: Mapping[str, Any], reset: Iterable[str]
) -> dict[str, Any]:
    changed = dict(stored)
    for name in reset:
        changed.pop(name, None)
    for name, value in values.items():
        changed[name] = _tidy(name, value)
    return {name: value for name, value in changed.items() if value is not None}


def split_from_defaults(
    settings: Settings, names: Iterable[str]
) -> tuple[dict[str, Any], set[str]]:
    """The values to save, and the names that need no value, as it is the default."""
    to_save = {}
    defaults = set()
    for name in names:
        item = option(name)
        value = plain_value(settings, item)
        if value is None or value == item.default:
            defaults.add(name)
        else:
            to_save[name] = value
    return to_save, defaults


def _tidy(name: str, value: Any) -> Any:
    key = option(name).key
    if isinstance(value, str) and key in TRIMMED_KEYS:
        value = value.strip().lower() if key == "provider" else value.strip()
    return None if value == "" else value
