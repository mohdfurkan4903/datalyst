from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from pydantic import ValidationError

from datalyst.config.options.all_options import OPTIONS, OPTIONS_BY_NAME
from datalyst.config.settings import Settings
from datalyst.core.exceptions import ConfigurationError
from datalyst.core.invalid_values import reason


class Source(StrEnum):
    DEFAULT = "default"
    METASTORE = "metastore"
    ENVIRONMENT = "env"


@dataclass(frozen=True)
class Resolved:
    settings: Settings
    sources: dict[str, Source]


def resolve(stored: Mapping[str, Any], environ: Mapping[str, str]) -> Resolved:
    """Combine defaults, stored values and environment overrides into Settings."""
    values: dict[str, Any] = {}
    sources = {item.name: Source.DEFAULT for item in OPTIONS}
    for name, value in stored.items():
        if name in OPTIONS_BY_NAME:
            values[OPTIONS_BY_NAME[name].field] = value
            sources[name] = Source.METASTORE
    for name, value in env_overrides(environ).items():
        values[OPTIONS_BY_NAME[name].field] = _blank_to_none(value)
        sources[name] = Source.ENVIRONMENT
    return Resolved(validate(values), sources)


def env_overrides(environ: Mapping[str, str]) -> dict[str, str]:
    """Settings pinned by ``DATALYST__SECTION__KEY`` variables, by option name."""
    found = {}
    for item in OPTIONS:
        value = environ.get(item.env_var)
        if value is not None:
            found[item.name] = value
    return found


def _blank_to_none(value: str) -> str | None:
    return value if value.strip() else None


def validate(values: Mapping[str, Any]) -> Settings:
    try:
        return Settings.model_validate(dict(values))
    except ValidationError as e:
        problems = "; ".join(
            f"{_option_name(error['loc'])}: {reason(error)}" for error in e.errors()
        )
        raise ConfigurationError(f"Invalid settings: {problems}") from e


def _option_name(error_location: tuple) -> str:
    field = str(error_location[0]) if error_location else ""
    for item in OPTIONS:
        if item.field == field:
            return item.name
    return field
