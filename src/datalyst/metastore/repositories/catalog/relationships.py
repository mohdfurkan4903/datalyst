import psycopg

from datalyst.core.exceptions import NotFoundError
from datalyst.core.models import ColumnRef, TableRef
from datalyst.metastore.repositories.catalog.lookups import column_key, find_column_ids
from datalyst.metastore.repositories.catalog.part import CatalogPart
from datalyst.metastore.repositories.catalog.version import bump_version

JOIN_CONFIDENCE = 0.8


class Relationships(CatalogPart):
    """Which column (the child) refers to which other column (the parent)."""

    def relationships(self, source_id: int) -> list[dict]:
        with self._pool.connection() as conn:
            return conn.execute(
                """
                SELECT r.id, ft.schema_name || '.' || ft.name || '.' || fc.name AS child,
                       tt.schema_name || '.' || tt.name || '.' || tc.name AS parent,
                       r.origin, r.confidence, r.status, r.evidence
                FROM relationships r
                JOIN catalog_columns fc ON fc.id = r.from_column_id
                JOIN catalog_tables ft ON ft.id = fc.table_id
                JOIN catalog_columns tc ON tc.id = r.to_column_id
                JOIN catalog_tables tt ON tt.id = tc.table_id
                WHERE r.source_id = %s AND ft.removed_at IS NULL AND tt.removed_at IS NULL
                ORDER BY child, parent
                """,
                (source_id,),
            ).fetchall()

    def incoming_joins(self, source_id: int, table: TableRef) -> list[str]:
        """The columns of other tables that refer to this table."""
        with self._pool.connection() as conn:
            rows = conn.execute(
                """
                SELECT ft.schema_name || '.' || ft.name || '.' || fc.name AS child
                FROM relationships r
                JOIN catalog_columns fc ON fc.id = r.from_column_id
                JOIN catalog_tables ft ON ft.id = fc.table_id
                JOIN catalog_columns tc ON tc.id = r.to_column_id
                JOIN catalog_tables tt ON tt.id = tc.table_id
                WHERE r.source_id = %s AND r.status = 'active' AND r.confidence >= %s
                  AND tt.schema_name = %s AND tt.name = %s AND ft.removed_at IS NULL
                ORDER BY child
                """,
                (source_id, JOIN_CONFIDENCE, table.schema_name, table.name),
            ).fetchall()
        return [row["child"] for row in rows]

    def add_relationship(
        self, source_id: int, child: ColumnRef, parent: ColumnRef
    ) -> None:
        with self._pool.connection() as conn, conn.transaction():
            link(conn, source_id, child, parent)
            bump_version(conn, source_id)

    def set_relationship_status(
        self, source_id: int, relationship_id: int, status: str
    ) -> None:
        with self._pool.connection() as conn, conn.transaction():
            updated = conn.execute(
                """
                UPDATE relationships SET status = %s, updated_at = now()
                WHERE id = %s AND source_id = %s
                """,
                (status, relationship_id, source_id),
            ).rowcount
            if not updated:
                raise NotFoundError(f"Relationship {relationship_id} does not exist.")
            bump_version(conn, source_id)


def link(
    conn: psycopg.Connection, source_id: int, child: ColumnRef, parent: ColumnRef
) -> None:
    """A person says so: it is used, whatever Datalyst thought of it before."""
    column_ids = find_column_ids(conn, source_id)
    child_id = column_ids.get(column_key(child))
    parent_id = column_ids.get(column_key(parent))
    if not child_id or not parent_id:
        raise NotFoundError("Both columns must exist in the catalog.")
    conn.execute(
        """
        INSERT INTO relationships (
            source_id, from_column_id, to_column_id, origin, confidence, status
        ) VALUES (%s, %s, %s, 'human', 1, 'active')
        ON CONFLICT (from_column_id, to_column_id) DO UPDATE
        SET origin = 'human', confidence = 1, status = 'active', updated_at = now()
        """,
        (source_id, child_id, parent_id),
    )
