from collections.abc import Iterable, Mapping

import psycopg

from datalyst.core.models import SyncSummary, Table, TableRef
from datalyst.core.schema_diff import diff_columns
from datalyst.metastore.repositories.catalog.lookups import schemas_and_names, table_ref
from datalyst.metastore.repositories.catalog.part import CatalogPart
from datalyst.metastore.repositories.catalog.table_changes import (
    mark_descriptions_stale,
    record_change,
)
from datalyst.metastore.repositories.catalog.table_storage import store_tables
from datalyst.metastore.repositories.catalog.version import bump_version


class TableSync(CatalogPart):
    """Keeps the catalog in step with the tables of the source."""

    def fingerprints(self, source_id: int) -> dict[TableRef, str | None]:
        with self._pool.connection() as conn:
            rows = conn.execute(
                """
                SELECT schema_name, name, fingerprint FROM catalog_tables
                WHERE source_id = %s AND removed_at IS NULL
                """,
                (source_id,),
            ).fetchall()
        return {table_ref(row): row["fingerprint"] for row in rows}

    def apply_tables(
        self,
        source_id: int,
        tables: list[Table],
        fingerprints: Mapping[TableRef, str] | None = None,
    ) -> SyncSummary:
        fingerprints = fingerprints or {}
        summary = SyncSummary(tables=len(tables))
        if not tables:
            return summary
        with self._pool.connection() as conn, conn.transaction():
            stored = _find_stored_tables(conn, source_id, [t.ref for t in tables])
            store_tables(conn, source_id, tables, fingerprints)
            for table in tables:
                before = stored.get(table.ref)
                if before is None or before["removed"]:
                    summary.added.append(table.qualified_name)
                    record_change(conn, source_id, table.ref, "added")
                    continue
                changes = diff_columns(before["columns"], table)
                if changes or before["fingerprint"] != fingerprints.get(table.ref):
                    summary.altered.append(table.qualified_name)
                    record_change(conn, source_id, table.ref, "altered", changes)
                    mark_descriptions_stale(conn, before["id"], changes)
            if summary.changed:
                bump_version(conn, source_id)
        return summary

    def remove_tables(self, source_id: int, refs: Iterable[TableRef]) -> list[str]:
        refs = list(refs)
        if not refs:
            return []
        with self._pool.connection() as conn, conn.transaction():
            rows = conn.execute(
                """
                UPDATE catalog_tables t SET removed_at = now()
                FROM unnest(%s::text[], %s::text[]) AS k(schema_name, name)
                WHERE t.source_id = %s AND t.removed_at IS NULL
                  AND t.schema_name = k.schema_name AND t.name = k.name
                RETURNING t.schema_name, t.name
                """,
                (*schemas_and_names(refs), source_id),
            ).fetchall()
            removed = [table_ref(row) for row in rows]
            for ref in removed:
                record_change(conn, source_id, ref, "removed")
            if removed:
                bump_version(conn, source_id)
        return sorted(ref.qualified_name for ref in removed)

    def update_row_estimates(
        self, source_id: int, estimates: Mapping[TableRef, int | None]
    ) -> None:
        if not estimates:
            return
        with self._pool.connection() as conn:
            conn.execute(
                """
                UPDATE catalog_tables t SET row_estimate = k.row_estimate
                FROM unnest(%s::text[], %s::text[], %s::bigint[])
                    AS k(schema_name, name, row_estimate)
                WHERE t.source_id = %s
                  AND t.schema_name = k.schema_name AND t.name = k.name
                  AND t.row_estimate IS DISTINCT FROM k.row_estimate
                """,
                (*schemas_and_names(estimates), list(estimates.values()), source_id),
            )

    def recent_changes(self, source_id: int, limit: int = 20) -> list[dict]:
        with self._pool.connection() as conn:
            return conn.execute(
                """
                SELECT schema_name, table_name, change, details, detected_at
                FROM schema_changes WHERE source_id = %s
                ORDER BY id DESC LIMIT %s
                """,
                (source_id, limit),
            ).fetchall()


def _find_stored_tables(
    conn: psycopg.Connection, source_id: int, refs: list[TableRef]
) -> dict[TableRef, dict]:
    """``columns`` holds the data type of each column by its name."""
    rows = conn.execute(
        """
        SELECT t.id, t.schema_name, t.name, t.fingerprint,
               t.removed_at IS NOT NULL AS removed,
               coalesce(
                   jsonb_object_agg(c.name, c.data_type) FILTER (WHERE c.id IS NOT NULL),
                   '{}'
               ) AS columns
        FROM catalog_tables t
        JOIN unnest(%s::text[], %s::text[]) AS k(schema_name, name)
          ON k.schema_name = t.schema_name AND k.name = t.name
        LEFT JOIN catalog_columns c ON c.table_id = t.id
        WHERE t.source_id = %s
        GROUP BY t.id
        """,
        (*schemas_and_names(refs), source_id),
    ).fetchall()
    return {table_ref(row): row for row in rows}
