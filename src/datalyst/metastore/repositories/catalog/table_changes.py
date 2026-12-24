from collections.abc import Mapping

import psycopg
from psycopg.types.json import Jsonb

from datalyst.core.models import TableRef


def record_change(
    conn: psycopg.Connection,
    source_id: int,
    table: TableRef,
    change: str,
    details: Mapping[str, object] | None = None,
) -> None:
    conn.execute(
        """
        INSERT INTO schema_changes (source_id, schema_name, table_name, change, details)
        VALUES (%s, %s, %s, %s, %s)
        """,
        (source_id, table.schema_name, table.name, change, Jsonb(details or {})),
    )


def mark_descriptions_stale(
    conn: psycopg.Connection, table_id: int, changes: Mapping[str, object]
) -> None:
    """``changes`` comes from ``diff_columns``."""
    if changes.get("added") or changes.get("removed"):
        conn.execute(
            """
            UPDATE catalog_tables SET description_status = 'stale'
            WHERE id = %s AND description IS NOT NULL
            """,
            (table_id,),
        )
    if retyped := list(changes.get("retyped", {})):
        conn.execute(
            """
            UPDATE catalog_columns SET description_status = 'stale'
            WHERE table_id = %s AND name = ANY(%s) AND description IS NOT NULL
            """,
            (table_id, retyped),
        )
