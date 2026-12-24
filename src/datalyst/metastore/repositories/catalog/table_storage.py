from collections.abc import Mapping

import psycopg

from datalyst.core.models import Table, TableRef
from datalyst.metastore.repositories.catalog.declared_relationships import (
    replace_declared_relationships,
)
from datalyst.metastore.repositories.catalog.lookups import schemas_and_names, table_ref

_STORE_TABLE = """
INSERT INTO catalog_tables (
    source_id, schema_name, name, kind, row_estimate, comment, fingerprint, synced_at
) VALUES (%s, %s, %s, %s, %s, %s, %s, now())
ON CONFLICT (source_id, schema_name, name) DO UPDATE
SET kind = excluded.kind,
    fingerprint = excluded.fingerprint,
    row_estimate = excluded.row_estimate,
    comment = excluded.comment,
    synced_at = now(),
    removed_at = NULL
"""

_STORE_COLUMN = """
INSERT INTO catalog_columns (
    table_id, ordinal, name, data_type, nullable, is_primary_key, comment, sample_values
) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
ON CONFLICT (table_id, name) DO UPDATE
SET ordinal = excluded.ordinal,
    data_type = excluded.data_type,
    nullable = excluded.nullable,
    is_primary_key = excluded.is_primary_key,
    comment = excluded.comment,
    sample_values = excluded.sample_values
"""

_DELETE_MISSING_COLUMNS = """
DELETE FROM catalog_columns c
WHERE c.table_id = ANY(%(table_ids)s)
  AND NOT EXISTS (
      SELECT 1 FROM unnest(%(keep_tables)s::bigint[], %(keep_names)s::text[])
          AS keep(table_id, name)
      WHERE keep.table_id = c.table_id AND keep.name = c.name
  )
"""


def store_tables(
    conn: psycopg.Connection,
    source_id: int,
    tables: list[Table],
    fingerprints: Mapping[TableRef, str],
) -> None:
    """Adds or updates the tables with their columns and declared relationships."""
    with conn.cursor() as cursor:
        cursor.executemany(
            _STORE_TABLE,
            [
                (
                    source_id,
                    table.schema_name,
                    table.name,
                    table.kind.value,
                    table.row_estimate,
                    table.description,
                    fingerprints.get(table.ref),
                )
                for table in tables
            ],
        )
    table_ids = _find_table_ids(conn, source_id, [table.ref for table in tables])
    _store_columns(conn, tables, table_ids)
    replace_declared_relationships(conn, source_id, tables, list(table_ids.values()))


def _find_table_ids(
    conn: psycopg.Connection, source_id: int, refs: list[TableRef]
) -> dict[TableRef, int]:
    rows = conn.execute(
        """
        SELECT t.id, t.schema_name, t.name
        FROM catalog_tables t
        JOIN unnest(%s::text[], %s::text[]) AS k(schema_name, name)
          ON k.schema_name = t.schema_name AND k.name = t.name
        WHERE t.source_id = %s
        """,
        (*schemas_and_names(refs), source_id),
    ).fetchall()
    return {table_ref(row): row["id"] for row in rows}


def _store_columns(
    conn: psycopg.Connection, tables: list[Table], table_ids: Mapping[TableRef, int]
) -> None:
    rows = [
        (
            table_ids[table.ref],
            ordinal,
            column.name,
            column.data_type,
            column.nullable,
            column.name in table.primary_key,
            column.description,
            column.sample_values,
        )
        for table in tables
        for ordinal, column in enumerate(table.columns, start=1)
    ]
    with conn.cursor() as cursor:
        if rows:
            cursor.executemany(_STORE_COLUMN, rows)
        cursor.execute(
            _DELETE_MISSING_COLUMNS,
            {
                "table_ids": list(table_ids.values()),
                "keep_tables": [table_ids[t.ref] for t in tables for _ in t.columns],
                "keep_names": [c.name for t in tables for c in t.columns],
            },
        )
