_REF_FILTER = """
(%(names)s::text[] IS NULL
 OR (t.schema_name, t.name) IN (SELECT * FROM unnest(%(schemas)s::text[], %(names)s::text[])))
"""

_TABLE_DESCRIPTION = """
CASE WHEN t.description_origin = 'human' THEN t.description
     WHEN %(ai)s THEN coalesce(t.comment, t.description)
     ELSE t.comment END
"""

_COLUMN_DESCRIPTION = """
CASE WHEN c.description_origin = 'human' THEN c.description
     WHEN %(ai)s THEN coalesce(c.comment, c.description)
     ELSE c.comment END
"""

LOAD_SOURCE = "SELECT description FROM data_sources WHERE id = %(source)s"

LOAD_TABLES = f"""
SELECT t.id, t.schema_name, t.name, t.kind, t.row_estimate,
       {_TABLE_DESCRIPTION} AS description,
       CASE WHEN %(ai)s THEN t.synonyms ELSE '{{}}' END AS synonyms,
       CASE WHEN %(ai)s THEN t.example_questions ELSE '{{}}' END AS example_questions
FROM catalog_tables t
WHERE t.source_id = %(source)s AND t.removed_at IS NULL AND {_REF_FILTER}
ORDER BY t.schema_name, t.name
"""

LOAD_COLUMNS = f"""
SELECT c.table_id, c.name, c.data_type, c.nullable, c.is_primary_key,
       {_COLUMN_DESCRIPTION} AS description, c.sample_values, c.profile,
       CASE WHEN %(ai)s THEN c.synonyms ELSE '{{}}' END AS synonyms
FROM catalog_columns c
JOIN catalog_tables t ON t.id = c.table_id
WHERE t.source_id = %(source)s AND t.removed_at IS NULL AND {_REF_FILTER}
ORDER BY c.table_id, c.ordinal
"""

LOAD_RELATIONSHIPS = f"""
SELECT fc.table_id, fc.name AS column_name,
       tt.schema_name || '.' || tt.name AS references_table,
       tc.name AS references_column
FROM relationships r
JOIN catalog_columns fc ON fc.id = r.from_column_id
JOIN catalog_tables t ON t.id = fc.table_id
JOIN catalog_columns tc ON tc.id = r.to_column_id
JOIN catalog_tables tt ON tt.id = tc.table_id
WHERE r.source_id = %(source)s
  AND r.status = 'active'
  AND r.confidence >= %(min_confidence)s
  AND (%(origins)s::text[] IS NULL OR r.origin = ANY(%(origins)s::text[]))
  AND tt.removed_at IS NULL
  AND {_REF_FILTER}
ORDER BY fc.table_id, fc.ordinal
"""
