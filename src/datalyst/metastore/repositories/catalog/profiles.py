from collections.abc import Mapping
from datetime import timedelta

import psycopg
from psycopg.types.json import Jsonb

from datalyst.core.models import ColumnProfile, TableRef, ValueCount
from datalyst.metastore.repositories.catalog.lookups import find_table_id, table_ref
from datalyst.metastore.repositories.catalog.part import CatalogPart
from datalyst.metastore.repositories.catalog.version import bump_version


class Profiles(CatalogPart):
    """Statistics, sample values and frequent values of the columns."""

    def tables_to_profile(
        self, source_id: int, older_than: timedelta, limit: int = 500
    ) -> list[TableRef]:
        with self._pool.connection() as conn:
            rows = conn.execute(
                """
                SELECT schema_name, name FROM catalog_tables
                WHERE source_id = %s AND removed_at IS NULL
                  AND (profiled_at IS NULL OR profiled_at < now() - %s)
                ORDER BY profiled_at NULLS FIRST, id
                LIMIT %s
                """,
                (source_id, older_than, limit),
            ).fetchall()
        return [table_ref(row) for row in rows]

    def save_profiles(
        self,
        source_id: int,
        table: TableRef,
        profiles: Mapping[str, ColumnProfile],
        values: Mapping[str, list[ValueCount]],
        sample_values: Mapping[str, list[str]],
    ) -> bool:
        """Returns False if the table is gone. The mappings go by column name."""
        with self._pool.connection() as conn, conn.transaction():
            table_id = find_table_id(conn, source_id, table)
            if table_id is None:
                return False
            rows = conn.execute(
                "SELECT id, name FROM catalog_columns WHERE table_id = %s", (table_id,)
            )
            column_ids = {row["name"]: row["id"] for row in rows}
            _store_profiles(conn, column_ids, profiles, sample_values)
            _replace_frequent_values(conn, column_ids, values)
            conn.execute(
                "UPDATE catalog_tables SET profiled_at = now() WHERE id = %s",
                (table_id,),
            )
            bump_version(conn, source_id)
        return True


def _store_profiles(
    conn: psycopg.Connection,
    column_ids: Mapping[str, int],
    profiles: Mapping[str, ColumnProfile],
    sample_values: Mapping[str, list[str]],
) -> None:
    rows = [
        (
            Jsonb(profile.model_dump(mode="json", exclude_defaults=True)),
            profile.semantic_type.value if profile.semantic_type else None,
            sample_values.get(name, []),
            column_ids[name],
        )
        for name, profile in profiles.items()
        if name in column_ids
    ]
    with conn.cursor() as cursor:
        cursor.executemany(
            """
            UPDATE catalog_columns
            SET profile = %s, semantic_type = %s, sample_values = %s
            WHERE id = %s
            """,
            rows,
        )


def _replace_frequent_values(
    conn: psycopg.Connection,
    column_ids: Mapping[str, int],
    values: Mapping[str, list[ValueCount]],
) -> None:
    rows = [
        (column_ids[name], item.value, item.count)
        for name, items in values.items()
        if name in column_ids
        for item in items
    ]
    with conn.cursor() as cursor:
        cursor.execute(
            "DELETE FROM column_values WHERE column_id = ANY(%s)",
            (list(column_ids.values()),),
        )
        if rows:
            cursor.executemany(
                """
                INSERT INTO column_values (column_id, value, frequency)
                VALUES (%s, %s, %s) ON CONFLICT DO NOTHING
                """,
                rows,
            )
