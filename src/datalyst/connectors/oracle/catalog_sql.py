"""Queries for an Oracle database's tables, columns, keys and comments.

Everything comes from the ``ALL_`` dictionary views, which list only what the
user may read. Row counts are the optimizer's (``NUM_ROWS``): absent until
statistics are gathered, which Oracle does by itself every night.
"""

from collections.abc import Sequence

from datalyst.connectors.oracle.names import schema_name
from datalyst.core.models import TableRef

# An IN list takes at most 1000 items.
MAX_TABLES_PER_QUERY = 400

# Tables Oracle makes for its own features inside a user's schema: the recycle
# bin, materialized view logs, text indexes, queues.
_NOT_INTERNAL = " AND ".join(
    f"t.table_name NOT LIKE '{prefix}%'"
    for prefix in ("BIN$", "MLOG$", "RUPD$", "DR$", "AQ$", "SYS_IOT_OVER")
)


def tables_filter(
    schemas: Sequence[str], tables: Sequence[TableRef] | None
) -> tuple[str, dict[str, str]]:
    """A WHERE clause on the ``owner`` and ``table_name`` of ``t``, and its values."""
    values: dict[str, str] = {}
    if schemas:
        for i, name in enumerate(schemas):
            values[f"s{i}"] = schema_name(name)
        clause = f"t.owner IN ({', '.join(f':{name}' for name in values)})"
    else:
        clause = (
            "t.owner IN (SELECT username FROM all_users WHERE oracle_maintained = 'N')"
        )
    if tables is not None:
        pairs = []
        for i, table in enumerate(tables):
            values[f"o{i}"], values[f"t{i}"] = table.schema_name, table.name
            pairs.append(f"(:o{i}, :t{i})")
        clause += f" AND (t.owner, t.table_name) IN ({', '.join(pairs)})"
    return clause, values


def tables_sql(where: str) -> str:
    return f"""
SELECT t.owner AS schema_name, t.table_name AS table_name, t.table_type AS table_type,
       t.row_estimate AS row_estimate, c.comments AS table_comment
FROM (
    SELECT a.owner, a.table_name,
           CASE WHEN m.mview_name IS NULL THEN 'TABLE'
                ELSE 'MATERIALIZED VIEW' END AS table_type,
           a.num_rows AS row_estimate
    FROM all_tables a
    LEFT JOIN all_mviews m ON m.owner = a.owner AND m.mview_name = a.table_name
    WHERE a.nested = 'NO' AND a.secondary = 'N' AND a.dropped = 'NO'
      AND (a.iot_type IS NULL OR a.iot_type = 'IOT')
    UNION ALL
    SELECT v.owner, v.view_name, 'VIEW', NULL FROM all_views v
) t
LEFT JOIN all_tab_comments c ON c.owner = t.owner AND c.table_name = t.table_name
WHERE {_NOT_INTERNAL} AND {where}
ORDER BY t.owner, t.table_name
"""


def columns_sql(where: str) -> str:
    return f"""
SELECT t.owner AS schema_name, t.table_name AS table_name, t.column_name AS column_name,
       t.data_type AS data_type, t.data_length AS data_length,
       t.char_length AS char_length, t.data_precision AS data_precision,
       t.data_scale AS data_scale, t.nullable AS nullable, c.comments AS column_comment
FROM all_tab_cols t
LEFT JOIN all_col_comments c
       ON c.owner = t.owner AND c.table_name = t.table_name
      AND c.column_name = t.column_name
WHERE t.hidden_column = 'NO' AND {where}
ORDER BY t.owner, t.table_name, t.column_id
"""


def constraints_sql(where: str) -> str:
    # Disabled foreign keys count too: data warehouses declare them that way
    # to describe their tables without the cost of checking.
    return f"""
SELECT t.owner AS schema_name, t.table_name AS table_name,
       CASE t.constraint_type WHEN 'P' THEN 'PRIMARY KEY' ELSE 'FOREIGN KEY' END AS kind,
       cc.column_name AS column_name, rc.owner AS ref_schema,
       rc.table_name AS ref_table, rc.column_name AS ref_column
FROM all_constraints t
JOIN all_cons_columns cc
  ON cc.owner = t.owner AND cc.constraint_name = t.constraint_name
 AND cc.table_name = t.table_name
LEFT JOIN all_cons_columns rc
  ON rc.owner = t.r_owner AND rc.constraint_name = t.r_constraint_name
 AND rc.position = cc.position
WHERE t.constraint_type IN ('P', 'R') AND {where}
ORDER BY t.owner, t.table_name, t.constraint_name, cc.position
"""


RELATION_INFO_SQL = """
SELECT 'TABLE' AS table_type, num_rows AS row_estimate FROM all_tables
WHERE owner = :s AND table_name = :t
UNION ALL
SELECT 'VIEW', NULL FROM all_views WHERE owner = :s AND view_name = :t
"""

COLUMN_TYPE_SQL = """
SELECT data_type AS data_type FROM all_tab_cols
WHERE owner = :s AND table_name = :t AND column_name = :c
"""
