import json

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import set_json_dumps
from psycopg.types.string import StrDumperUnknown
from psycopg_pool import ConnectionPool, PoolTimeout

from datalyst.core.exceptions import MetastoreError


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


def create_pool(
    url: str, *, min_size: int = 1, max_size: int = 10, timeout: float = 10
) -> ConnectionPool:
    pool = ConnectionPool(
        url,
        min_size=min_size,
        max_size=max_size,
        timeout=timeout,
        kwargs={"row_factory": dict_row},
        configure=_drop_nuls,
        open=True,
    )
    try:
        pool.wait(timeout=timeout)
    except PoolTimeout as e:
        pool.close()
        raise MetastoreError(f"Cannot connect to the metastore: {e}") from e
    return pool
