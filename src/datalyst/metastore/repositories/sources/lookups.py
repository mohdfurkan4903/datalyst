from typing import Literal

from psycopg_pool import ConnectionPool

from datalyst.core.exceptions import NotFoundError
from datalyst.core.models import DataSourceInfo

# Without the connection: that has secrets (see connections.py).
SOURCE_COLUMNS = """
id, name, kind, description, owner_id, include_schemas, llm_data_policy, open_to_all,
sync_interval_seconds, catalog_version, status, status_detail, last_synced_at,
last_checked_at, next_check_at, created_at
"""


def find_source(
    pool: ConnectionPool, column: Literal["id", "name"], value: int | str
) -> DataSourceInfo:
    with pool.connection() as conn:
        row = conn.execute(
            f"SELECT {SOURCE_COLUMNS} FROM data_sources WHERE {column} = %s", (value,)
        ).fetchone()
    if row is None:
        raise NotFoundError(f"Data source '{value}' does not exist.")
    return DataSourceInfo(**row)


def source_not_found(source_id: int) -> NotFoundError:
    return NotFoundError(f"Data source {source_id} does not exist.")
