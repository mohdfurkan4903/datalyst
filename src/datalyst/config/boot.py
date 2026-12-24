from functools import lru_cache

from pydantic import Field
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

    def require_metastore_url(self) -> str:
        if not self.metastore_url:
            raise ConfigurationError(
                "Set DATALYST_METASTORE_URL to the metastore's address."
            )
        return self.metastore_url


@lru_cache
def get_boot_settings() -> BootSettings:
    return BootSettings()
