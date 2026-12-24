import psycopg

from datalyst.core.models import Table
from datalyst.metastore.repositories.catalog.lookups import find_column_ids


def replace_declared_relationships(
    conn: psycopg.Connection, source_id: int, tables: list[Table], table_ids: list[int]
) -> None:
    """Declared relationships are the foreign keys of the source's own database."""
    conn.execute(
        """
        DELETE FROM relationships r
        USING catalog_columns c
        WHERE r.from_column_id = c.id
          AND r.origin = 'declared'
          AND c.table_id = ANY(%s)
        """,
        (table_ids,),
    )
    column_ids = find_column_ids(conn, source_id)
    rows = []
    for table in tables:
        for key in table.foreign_keys:
            parent_schema, _, parent_table = key.references_table.partition(".")
            child_id = column_ids.get((table.schema_name, table.name, key.column))
            parent_id = column_ids.get(
                (parent_schema, parent_table, key.references_column)
            )
            if child_id and parent_id:
                rows.append((source_id, child_id, parent_id))
    if rows:
        with conn.cursor() as cursor:
            cursor.executemany(
                """
                INSERT INTO relationships (source_id, from_column_id, to_column_id, origin)
                VALUES (%s, %s, %s, 'declared')
                ON CONFLICT (from_column_id, to_column_id) DO UPDATE
                SET origin = 'declared', confidence = 1, status = 'active',
                    updated_at = now()
                """,
                rows,
            )
