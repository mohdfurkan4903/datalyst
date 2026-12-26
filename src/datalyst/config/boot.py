from functools import lru_cache
from typing import Self

import psycopg
from psycopg.conninfo import conninfo_to_dict
from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from datalyst.core.exceptions import ConfigurationError


class BootSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="DATALYST_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    metastore_url: str | None = None
    metastore_pool_min_size: int = Field(default=1, ge=0)
    metastore_pool_max_size: int = Field(default=10, ge=1)
    # Folder of SQLite files that may be added as data sources. Only here, not on
    # the Settings page: it decides which files on the server can be read.
    sqlite_dir: str | None = None

    @model_validator(mode="after")
    def _check_pool_sizes(self) -> Self:
        if self.metastore_pool_min_size > self.metastore_pool_max_size:
            raise ValueError(
                "DATALYST_METASTORE_POOL_MIN_SIZE is larger than "
                "DATALYST_METASTORE_POOL_MAX_SIZE"
            )
        return self

    def require_metastore_url(self) -> str:
        if not self.metastore_url:
            raise ConfigurationError(
                "Set DATALYST_METASTORE_URL to the metastore's address."
            )
        try:
            conninfo_to_dict(self.metastore_url)
        except psycopg.ProgrammingError:
            # Without the driver's text, which repeats the address and its password.
            raise ConfigurationError(
                "DATALYST_METASTORE_URL is not an address of PostgreSQL. It looks like "
                "this: postgresql://user:password@host:5432/datalyst. Characters such "
                "as @ or / in the password are written as %40 or %2F."
            ) from None
        return self.metastore_url


@lru_cache
def get_boot_settings() -> BootSettings:
    return BootSettings()
