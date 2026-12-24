from collections.abc import Iterable, Mapping

import psycopg

from datalyst.core.models import ColumnRef, TableRef

ColumnKey = tuple[str, str, str]


def table_ref(row: Mapping) -> TableRef:
    return TableRef(schema_name=row["schema_name"], name=row["name"])


def schemas_and_names(tables: Iterable[TableRef]) -> tuple[list[str], list[str]]:
    """Two lists for ``unnest(schemas, names)``."""
    tables = list(tables)
    return [table.schema_name for table in tables], [table.name for table in tables]


def column_key(column: ColumnRef) -> ColumnKey:
    return column.table.schema_name, column.table.name, column.column


def find_table_id(
    conn: psycopg.Connection, source_id: int, table: TableRef
) -> int | None:
    row = conn.execute(
        """
        SELECT id FROM catalog_tables
        WHERE source_id = %s AND schema_name = %s AND name = %s
          AND removed_at IS NULL
        """,
        (source_id, table.schema_name, table.name),
    ).fetchone()
    return row["id"] if row else None


def find_column_ids(conn: psycopg.Connection, source_id: int) -> dict[ColumnKey, int]:
    rows = conn.execute(
        """
        SELECT c.id, t.schema_name, t.name AS table_name, c.name
        FROM catalog_columns c
        JOIN catalog_tables t ON t.id = c.table_id
        WHERE t.source_id = %s AND t.removed_at IS NULL
        """,
        (source_id,),
    )
    return {
        (row["schema_name"], row["table_name"], row["name"]): row["id"] for row in rows
    }
