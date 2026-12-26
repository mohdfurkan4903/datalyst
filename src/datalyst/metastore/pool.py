import json
import logging
import time
from typing import Any

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import set_json_dumps
from psycopg.types.string import StrDumperUnknown
from psycopg_pool import ConnectionPool, PoolTimeout

from datalyst.core.exceptions import MetastoreError, brief

# Notice within about a minute that the server is gone (its machine or the network
# went down), rather than wait for an answer for hours.
KEEPALIVE = {
    "keepalives_idle": 30,
    "keepalives_interval": 10,
    "keepalives_count": 3,
    "tcp_user_timeout": 60_000,
}


class _StorableText(StrDumperUnknown):
    def dump(self, obj: str):
        return super().dump(storable(obj))


def storable(value):
    """Postgres text and jsonb can't hold NUL characters, which can turn up in
    pasted questions, uploaded files and driver messages: drop them."""
    if isinstance(value, str):
        return value.replace("\x00", "")
    if isinstance(value, dict):
        return {storable(k): storable(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [storable(v) for v in value]
    return value


def _drop_nuls(conn: psycopg.Connection) -> None:
    conn.adapters.register_dumper(str, _StorableText)
    set_json_dumps(lambda value: json.dumps(storable(value)), conn)


def _reason(url: str, seconds: float = 5) -> str | None:
    """Why there is no connection: the pool only says that it waited."""
    try:
        psycopg.connect(url, connect_timeout=int(seconds)).close()
    except psycopg.Error as e:
        return brief(e)
    return None


class MetastorePool(ConnectionPool):
    """Answers soon that the database is away, and notices soon that it is back. A page
    asks for several things one after the other, and each would wait its full time."""

    # So long a connection may take before the database itself is asked.
    seconds_until_asked = 2.0
    # So long the answer "away" holds for all other requests.
    seconds_taken_as_away = 1.0

    def __init__(self, *args: Any, **options: Any) -> None:
        self._away_until = 0.0
        self._why_away = ""
        super().__init__(*args, **options)

    def getconn(self, timeout: float | None = None) -> psycopg.Connection:
        if time.monotonic() < self._away_until:
            raise PoolTimeout(self._why_away)
        longest = self.timeout if timeout is None else timeout
        if longest <= self.seconds_until_asked:
            return super().getconn(longest)
        try:
            return super().getconn(self.seconds_until_asked)
        except PoolTimeout:
            reason = _reason(self.conninfo, self.seconds_until_asked)
            # FATAL is an answer of its own, such as that it has too many connections.
            if reason and "FATAL" not in reason:
                self._why_away = reason
                self._away_until = time.monotonic() + self.seconds_taken_as_away
                raise PoolTimeout(reason) from None
        # It answers: all connections are in use, or the pool is about to have one.
        return super().getconn(longest - self.seconds_until_asked)


def create_pool(
    url: str, *, min_size: int = 1, max_size: int = 10, timeout: float = 10
) -> ConnectionPool:
    pool_log = logging.getLogger("psycopg.pool")
    before = pool_log.level
    pool_log.setLevel(logging.ERROR)  # it would report every attempt
    pool = MetastorePool(
        url,
        min_size=min_size,
        max_size=max_size,
        timeout=timeout,
        # Attempts are further and further apart. Starting over soon finds a database
        # that is back at once, and not only minutes later.
        reconnect_timeout=timeout / 2,
        kwargs={"row_factory": dict_row, **KEEPALIVE},
        configure=_drop_nuls,
        # After a restart of the database the pool is full of dead connections:
        # without this, each would fail somebody's request.
        check=ConnectionPool.check_connection,
        open=True,
    )
    try:
        pool.wait(timeout=timeout)
    except PoolTimeout as e:
        pool.close()
        raise MetastoreError(
            "Cannot connect to Datalyst's own database (DATALYST_METASTORE_URL): "
            f"{_reason(url) or e}"
        ) from e
    finally:
        pool_log.setLevel(before)
    return pool
