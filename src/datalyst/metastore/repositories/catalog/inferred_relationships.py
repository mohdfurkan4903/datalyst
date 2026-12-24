import psycopg
from psycopg.types.json import Jsonb

from datalyst.core.models import InferredRelationship
from datalyst.metastore.repositories.catalog.lookups import column_key, find_column_ids
from datalyst.metastore.repositories.catalog.part import CatalogPart
from datalyst.metastore.repositories.catalog.version import bump_version

_DELETE_OTHERS = """
DELETE FROM relationships
WHERE source_id = %s AND origin = 'inferred' AND status = 'active'
  AND (from_column_id, to_column_id) NOT IN (
      SELECT * FROM unnest(%s::bigint[], %s::bigint[])
  )
"""

_STORE_RELATIONSHIP = """
INSERT INTO relationships (
    source_id, from_column_id, to_column_id, origin,
    confidence, evidence
) VALUES (%s, %s, %s, 'inferred', %s, %s)
ON CONFLICT (from_column_id, to_column_id) DO UPDATE
SET confidence = excluded.confidence,
    evidence = excluded.evidence,
    updated_at = now()
WHERE relationships.origin = 'inferred'
  AND relationships.status = 'active'
  AND (relationships.confidence, relationships.evidence)
      IS DISTINCT FROM (excluded.confidence, excluded.evidence)
"""


class InferredRelationships(CatalogPart):
    """Relationships that Datalyst found by comparing names and values."""

    def replace_inferred_relationships(
        self, source_id: int, relationships: list[InferredRelationship]
    ) -> int:
        """Returns how many changed. Those that a person decided on stay as they are."""
        with self._pool.connection() as conn, conn.transaction():
            rows = _relationship_rows(conn, source_id, relationships)
            child_ids = [child_id for _, child_id, *_ in rows]
            parent_ids = [parent_id for _, _, parent_id, *_ in rows]
            changed = conn.execute(
                _DELETE_OTHERS, (source_id, child_ids, parent_ids)
            ).rowcount
            with conn.cursor() as cursor:
                for row in rows:
                    cursor.execute(_STORE_RELATIONSHIP, row)
                    changed += cursor.rowcount
            if changed:
                bump_version(conn, source_id)
        return changed


def _relationship_rows(
    conn: psycopg.Connection, source_id: int, relationships: list[InferredRelationship]
) -> list[tuple[int, int, int, float, Jsonb]]:
    column_ids = find_column_ids(conn, source_id)
    rows = []
    for relationship in relationships:
        child_id = column_ids.get(column_key(relationship.child))
        parent_id = column_ids.get(column_key(relationship.parent))
        if child_id and parent_id:
            evidence = Jsonb(relationship.evidence)
            rows.append(
                (source_id, child_id, parent_id, relationship.confidence, evidence)
            )
    return rows
