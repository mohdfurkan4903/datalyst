from dataclasses import dataclass
from enum import StrEnum
from typing import Any, get_args

from pydantic import SecretStr

from datalyst.config.settings import Settings

ENV_PREFIX = "DATALYST__"


class OptionType(StrEnum):
    TEXT = "text"
    SECRET = "secret"
    INTEGER = "integer"
    NUMBER = "number"
    BOOLEAN = "boolean"


OPTION_TYPES = {
    str: OptionType.TEXT,
    SecretStr: OptionType.SECRET,
    int: OptionType.INTEGER,
    float: OptionType.NUMBER,
    bool: OptionType.BOOLEAN,
}


@dataclass(frozen=True)
class Option:
    section: str
    key: str
    description: str
    choices: tuple[str, ...] = ()

    @property
    def name(self) -> str:
        return f"{self.section}.{self.key}"

    @property
    def field(self) -> str:
        return f"{self.section}_{self.key}"

    @property
    def env_var(self) -> str:
        return f"{ENV_PREFIX}{self.section.upper()}__{self.key.upper()}"

    @property
    def type(self) -> OptionType:
        annotation = Settings.model_fields[self.field].annotation
        if optional_types := get_args(annotation):  # such as ``str | None``
            return OPTION_TYPES[optional_types[0]]
        return OPTION_TYPES[annotation]

    @property
    def secret(self) -> bool:
        return self.type == OptionType.SECRET

    @property
    def default(self) -> Any:
        return Settings.model_fields[self.field].default


def plain_value(settings: Settings, item: Option) -> Any:
    value = getattr(settings, item.field)
    if isinstance(value, SecretStr):
        return value.get_secret_value()
    return value
