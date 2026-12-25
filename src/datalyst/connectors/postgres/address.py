from dataclasses import dataclass
from typing import Any

import psycopg
from psycopg.conninfo import conninfo_to_dict

from datalyst.core.exceptions import ConfigurationError

DEFAULT_PORT = 5432


@dataclass(frozen=True)
class Address:
    host: str
    port: int  # of the first host, if there are several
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
            port=_first_port(str(parameters.get("port") or "")),
            user=str(parameters.get("user") or ""),
            parameters=parameters,
        )

    @property
    def names_one_host(self) -> bool:
        is_socket_folder = self.host.startswith("/")
        return bool(self.host) and "," not in self.host and not is_socket_folder


def _first_port(ports: str) -> int:
    """``ports`` is one for all hosts, or one for each: "5432,5433"."""
    first = ports.split(",")[0].strip()
    try:
        return int(first or DEFAULT_PORT)
    except ValueError as e:
        raise ConfigurationError(
            f"Invalid PostgreSQL address: '{first}' is not a port number."
        ) from e
