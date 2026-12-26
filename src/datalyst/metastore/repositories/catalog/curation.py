import psycopg

from datalyst.core.exceptions import NotFoundError
from datalyst.core.models import TableRef
from datalyst.metastore.repositories.catalog.lookups import find_table_id
from datalyst.metastore.repositories.catalog.part import CatalogPart
from datalyst.metastore.repositories.catalog.version import bump_version
from datalyst.metastore.repositories.sources.lookups import source_not_found


class Curation(CatalogPart):
    """What people see of the descriptions, and change."""

    def curation(self, source_id: int, table: TableRef) -> dict:
        with self._pool.connection() as conn:
            row = conn.execute(
                """
                SELECT id, schema_name, name, kind, row_estimate, comment, description,
                       description_origin, description_status, synonyms,
                       example_questions, synced_at, profiled_at, described_at
                FROM catalog_tables
                WHERE source_id = %s AND schema_name = %s AND name = %s
                  AND removed_at IS NULL
                """,
                (source_id, table.schema_name, table.name),
            ).fetchone()
            if row is None:
                raise _table_not_found(table)
            row["columns"] = conn.execute(
                """
                SELECT name, data_type, nullable, is_primary_key, comment, description,
                       description_origin, description_status, semantic_type,
                       synonyms, sample_values, profile
                FROM catalog_columns WHERE table_id = %s ORDER BY ordinal
                """,
                (row.pop("id"),),
            ).fetchall()
        return row

    def stale_descriptions(self, source_id: int) -> list[dict]:
        """``column_name`` is None for the description of a table."""
        with self._pool.connection() as conn:
            return conn.execute(
                """
                SELECT t.schema_name || '.' || t.name AS table_name, NULL AS column_name,
                       t.description, t.description_origin
                FROM catalog_tables t
                WHERE t.source_id = %(s)s AND t.removed_at IS NULL
                  AND t.description_status = 'stale'
                UNION ALL
                SELECT t.schema_name || '.' || t.name, c.name, c.description,
                       c.description_origin
                FROM catalog_columns c JOIN catalog_tables t ON t.id = c.table_id
                WHERE t.source_id = %(s)s AND t.removed_at IS NULL
                  AND c.description_status = 'stale'
                ORDER BY 1, 2 NULLS FIRST
                """,
                {"s": source_id},
            ).fetchall()

    def set_description(
        self,
        source_id: int,
        table: TableRef,
        description: str | None,
        column: str | None = None,
    ) -> None:
        """Without a description, the AI model may write one again."""
        with self._pool.connection() as conn, conn.transaction():
            describe(conn, source_id, table, column, description)
            bump_version(conn, source_id)

    def describe_source(self, source_id: int, description: str | None) -> None:
        with self._pool.connection() as conn, conn.transaction():
            describe_whole_source(conn, source_id, description)
            bump_version(conn, source_id)


def describe_whole_source(
    conn: psycopg.Connection, source_id: int, description: str | None
) -> None:
    updated = conn.execute(
        "UPDATE data_sources SET description = %s WHERE id = %s",
        (description, source_id),
    ).rowcount
    if not updated:
        raise source_not_found(source_id)


def describe(
    conn: psycopg.Connection,
    source_id: int,
    table: TableRef,
    column: str | None,
    description: str | None,
) -> None:
    """Without a ``column``, the table itself."""
    table_id = find_table_id(conn, source_id, table)
    if table_id is None:
        raise _table_not_found(table)
    if column is None:
        _describe_table(conn, table_id, description)
    elif not _describe_column(conn, table_id, column, description):
        raise NotFoundError(f"Column {table.qualified_name}.{column} does not exist.")


def _table_not_found(table: TableRef) -> NotFoundError:
    return NotFoundError(f"Table {table.qualified_name} is not in the catalog.")


def _origin_and_status(description: str | None) -> tuple[str | None, str | None]:
    return ("human", "approved") if description else (None, None)


def _describe_table(
    conn: psycopg.Connection, table_id: int, description: str | None
) -> None:
    conn.execute(
        """
        UPDATE catalog_tables
        SET description = %s, description_origin = %s,
            description_status = %s, description_hash = NULL
        WHERE id = %s
        """,
        (description, *_origin_and_status(description), table_id),
    )


def _describe_column(
    conn: psycopg.Connection, table_id: int, column: str, description: str | None
) -> bool:
    """Returns False if there is no such column."""
    updated = conn.execute(
        """
        UPDATE catalog_columns
        SET description = %s, description_origin = %s, description_status = %s
        WHERE table_id = %s AND name = %s
        """,
        (description, *_origin_and_status(description), table_id, column),
    ).rowcount
    return updated > 0
