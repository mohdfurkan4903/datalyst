from collections.abc import Iterable, Sequence

from datalyst.core.models import TableRef

SAMPLE_MAX_DISTINCT = 25


def tables_filter(
    schemas: Iterable[str], tables: Sequence[TableRef] | None
) -> dict[str, list[str] | None]:
    """The parameters that limit the queries below to the wanted tables."""
    return {
        "schemas": sorted(schemas),
        "ref_schemas": (
            None if tables is None else [table.schema_name for table in tables]
        ),
        "ref_names": None if tables is None else [table.name for table in tables],
    }


_VISIBLE_RELATIONS = """
c.relkind IN ('r', 'p', 'v', 'm')
  AND NOT c.relispartition
  AND n.nspname NOT IN ('pg_catalog', 'information_schema')
  AND n.nspname NOT LIKE 'pg_toast%%'
  AND n.nspname NOT LIKE 'pg_temp%%'
  AND has_table_privilege(c.oid, 'SELECT')
  AND (cardinality(%(schemas)s::text[]) = 0 OR n.nspname = ANY(%(schemas)s::text[]))
  AND (
      %(ref_names)s::text[] IS NULL
      OR (n.nspname, c.relname) IN (
          SELECT * FROM unnest(%(ref_schemas)s::text[], %(ref_names)s::text[])
      )
  )
"""

_ROW_ESTIMATE = "CASE WHEN c.reltuples < 0 THEN NULL ELSE c.reltuples::bigint END"

FINGERPRINTS_SQL = f"""
SELECT n.nspname AS schema_name,
       c.relname AS name,
       c.relkind AS relkind,
       {_ROW_ESTIMATE} AS row_estimate,
       md5(concat_ws('|',
           obj_description(c.oid, 'pg_class'),
           (SELECT string_agg(
                       concat_ws(':', a.attname, format_type(a.atttypid, a.atttypmod),
                                 a.attnotnull, col_description(c.oid, a.attnum)),
                       ',' ORDER BY a.attnum)
              FROM pg_attribute a
             WHERE a.attrelid = c.oid AND a.attnum > 0 AND NOT a.attisdropped),
           (SELECT string_agg(pg_get_constraintdef(con.oid), ','
                              ORDER BY pg_get_constraintdef(con.oid))
              FROM pg_constraint con
             WHERE con.conrelid = c.oid AND con.contype IN ('p', 'f'))
       )) AS fingerprint
FROM pg_class c
JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE {_VISIBLE_RELATIONS}
ORDER BY 1, 2
"""

COLUMNS_SQL = f"""
SELECT n.nspname AS schema_name,
       c.relname AS table_name,
       a.attname AS column_name,
       format_type(a.atttypid, a.atttypmod) AS data_type,
       NOT a.attnotnull AS nullable,
       obj_description(c.oid, 'pg_class') AS table_comment,
       col_description(c.oid, a.attnum) AS column_comment,
       c.relkind AS relkind,
       t.typcategory AS type_category,
       {_ROW_ESTIMATE} AS row_estimate
FROM pg_class c
JOIN pg_namespace n ON n.oid = c.relnamespace
JOIN pg_attribute a ON a.attrelid = c.oid AND a.attnum > 0 AND NOT a.attisdropped
JOIN pg_type t ON t.oid = a.atttypid
WHERE {_VISIBLE_RELATIONS}
ORDER BY n.nspname, c.relname, a.attnum
"""

CONSTRAINTS_SQL = f"""
SELECT n.nspname AS schema_name,
       c.relname AS table_name,
       CASE con.contype WHEN 'p' THEN 'PRIMARY KEY' ELSE 'FOREIGN KEY' END AS kind,
       a.attname AS column_name,
       ref_n.nspname AS ref_schema,
       ref_c.relname AS ref_table,
       ref_a.attname AS ref_column
FROM pg_constraint con
JOIN pg_class c ON c.oid = con.conrelid
JOIN pg_namespace n ON n.oid = c.relnamespace
CROSS JOIN LATERAL unnest(con.conkey, con.confkey)
     WITH ORDINALITY AS k(attnum, ref_attnum, position)
JOIN pg_attribute a ON a.attrelid = c.oid AND a.attnum = k.attnum
LEFT JOIN pg_class ref_c ON ref_c.oid = con.confrelid
LEFT JOIN pg_namespace ref_n ON ref_n.oid = ref_c.relnamespace
LEFT JOIN pg_attribute ref_a
       ON ref_a.attrelid = con.confrelid AND ref_a.attnum = k.ref_attnum
WHERE con.contype IN ('p', 'f') AND {_VISIBLE_RELATIONS}
ORDER BY n.nspname, c.relname, con.conname, k.position
"""

SAMPLE_VALUES_SQL = """
SELECT s.schemaname AS schema_name,
       s.tablename AS table_name,
       s.attname AS column_name,
       s.most_common_vals::text::text[] AS common_values
FROM pg_stats s
WHERE s.most_common_vals IS NOT NULL
  AND s.n_distinct > 0
  AND s.n_distinct <= %(max_distinct)s
  AND (cardinality(%(schemas)s::text[]) = 0 OR s.schemaname = ANY(%(schemas)s::text[]))
  AND (
      %(ref_names)s::text[] IS NULL
      OR (s.schemaname, s.tablename) IN (
          SELECT * FROM unnest(%(ref_schemas)s::text[], %(ref_names)s::text[])
      )
  )
"""

COLUMN_STATS_SQL = """
SELECT attname AS column_name,
       null_frac AS null_fraction,
       n_distinct AS distinct_estimate,
       most_common_vals::text::text[] AS common_values,
       most_common_freqs AS common_frequencies,
       histogram_bounds::text::text[] AS histogram_bounds,
       avg_width AS average_width,
       correlation
FROM pg_stats
WHERE schemaname = %(schema)s AND tablename = %(table)s
ORDER BY inherited DESC
"""

RELATION_INFO_SQL = """
SELECT c.relkind,
       CASE WHEN c.reltuples < 0 THEN NULL ELSE c.reltuples::bigint END AS row_estimate
FROM pg_class c
JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE n.nspname = %(schema)s AND c.relname = %(table)s
"""
