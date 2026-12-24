from datalyst.core.models import TableDescription, TableRef
from datalyst.metastore.repositories.catalog.lookups import table_ref
from datalyst.metastore.repositories.catalog.part import CatalogPart
from datalyst.metastore.repositories.catalog.version import bump_version

_SAVE_TABLE_DESCRIPTION = """
UPDATE catalog_tables
SET description = CASE WHEN description_origin = 'human'
                       THEN description ELSE %(description)s END,
    description_status = CASE WHEN description_origin = 'human'
                              THEN description_status ELSE 'auto' END,
    description_origin = coalesce(description_origin, 'ai'),
    synonyms = %(synonyms)s,
    example_questions = %(questions)s,
    description_hash = %(key)s,
    described_at = now()
WHERE source_id = %(source)s AND schema_name = %(schema)s
  AND name = %(name)s AND removed_at IS NULL
RETURNING id
"""

_SAVE_COLUMN_DESCRIPTION = """
UPDATE catalog_columns
SET description = %s, description_origin = 'ai',
    description_status = 'auto', synonyms = %s
WHERE table_id = %s AND name = %s
  AND description_origin IS DISTINCT FROM 'human'
"""


class AiDescriptions(CatalogPart):
    """Descriptions that the AI model writes. They never replace a person's."""

    def description_state(self, source_id: int) -> dict[TableRef, dict]:
        """``description_hash`` is the key of the last ``save_description``, and
        ``incomplete`` says that a description is missing or out of date."""
        with self._pool.connection() as conn:
            rows = conn.execute(
                """
                SELECT t.schema_name, t.name, t.description_hash,
                       t.description IS NULL
                       OR (t.description_status = 'stale'
                           AND t.description_origin IS DISTINCT FROM 'human')
                       OR EXISTS (
                           SELECT 1 FROM catalog_columns c
                           WHERE c.table_id = t.id AND c.description_status = 'stale'
                             AND c.description_origin IS DISTINCT FROM 'human'
                       ) AS incomplete
                FROM catalog_tables t
                WHERE t.source_id = %s AND t.removed_at IS NULL
                """,
                (source_id,),
            ).fetchall()
        return {table_ref(row): row for row in rows}

    def save_description(
        self, source_id: int, table: TableRef, description: TableDescription, key: str
    ) -> None:
        """``key`` identifies what the description was made from."""
        with self._pool.connection() as conn, conn.transaction():
            row = conn.execute(
                _SAVE_TABLE_DESCRIPTION,
                {
                    "description": description.description,
                    "synonyms": description.synonyms,
                    "questions": description.example_questions,
                    "key": key,
                    "source": source_id,
                    "schema": table.schema_name,
                    "name": table.name,
                },
            ).fetchone()
            if row is None:
                return
            with conn.cursor() as cursor:
                cursor.executemany(
                    _SAVE_COLUMN_DESCRIPTION,
                    [
                        (column.description, column.synonyms, row["id"], name)
                        for name, column in description.columns.items()
                    ],
                )
            bump_version(conn, source_id)

    def clear_description_keys(self, source_id: int) -> None:
        """Has every table described again."""
        with self._pool.connection() as conn:
            conn.execute(
                "UPDATE catalog_tables SET description_hash = NULL WHERE source_id = %s",
                (source_id,),
            )
