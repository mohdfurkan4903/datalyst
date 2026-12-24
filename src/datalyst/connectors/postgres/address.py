from dataclasses import dataclass
from typing import Any

import psycopg
from psycopg.conninfo import conninfo_to_dict

from datalyst.core.exceptions import ConfigurationError

DEFAULT_PORT = 5432


@dataclass(frozen=True)
class Address:
    host: str
    port: int
    user: str
    parameters: dict[str, Any]  # all of the address, by the driver's names

    @classmethod
    def parse(cls, url: str) -> "Address":
        try:
            parameters = conninfo_to_dict(url)
        except psycopg.ProgrammingError as e:
            raise ConfigurationError(f"Invalid PostgreSQL address: {e}") from e
        return cls(
            host=str(parameters.get("host") or ""),
            port=int(parameters.get("port") or DEFAULT_PORT),
            user=str(parameters.get("user") or ""),
            parameters=parameters,
        )

    @property
    def names_one_host(self) -> bool:
        is_socket_folder = self.host.startswith("/")
        return bool(self.host) and "," not in self.host and not is_socket_folder
