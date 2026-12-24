"""Reading a SQL Server database's tables, columns, keys and comments.

Everything comes from the ``sys`` catalog views of the connected database,
which list only what the login may see. Comments are the ``MS_Description``
extended properties that SQL Server Management Studio and most modelling
tools write. Row counts come from ``sys.partitions``, readable without the
VIEW DATABASE STATE permission.
"""

from collections.abc import Sequence

from datalyst.core.models import TableRef

SYSTEM_SCHEMAS = ("sys", "INFORMATION_SCHEMA", "guest")
# SQL Server takes at most 2100 parameters a query; stay well below.
MAX_TABLES_PER_QUERY = 400


# The same in every query that lists tables, where ``o`` is the table's sys.objects row.
TABLE_TYPE = "CASE o.type WHEN 'U' THEN 'TABLE' ELSE 'VIEW' END AS table_type"
ROW_ESTIMATE = """(SELECT SUM(p.rows) FROM sys.partitions AS p
        WHERE p.object_id = o.object_id AND p.index_id IN (0, 1)) AS row_estimate"""


def table_filter(
    schemas: Sequence[str], tables: Sequence[TableRef] | None
) -> tuple[str, list[str]]:
    """A WHERE clause on ``s.name`` (schema) and ``o.name`` (table), with its
    values. Without ``schemas``: all but the system's. Without ``tables``: all."""
    if schemas:
        clause, values = f"s.name IN ({_placeholders(schemas)})", list(schemas)
    else:
        clause = f"s.name NOT IN ({_placeholders(SYSTEM_SCHEMAS)})"
        values = list(SYSTEM_SCHEMAS)
    if tables is None:
        return clause, values
    # A list of rows, not hundreds of ORs: SQL Server takes seconds to plan
    # those. OBJECT_ID avoids comparing names of different collations.
    wanted = ", ".join(["(%s, %s)"] * len(tables))
    clause += (
        " AND o.object_id IN (SELECT OBJECT_ID(QUOTENAME(w.s) + N'.' + "
        f"QUOTENAME(w.t)) FROM (VALUES {wanted}) AS w(s, t))"
    )
    for table in tables:
        values += [table.schema_name, table.name]
    return clause, values


def _placeholders(values: Sequence[str]) -> str:
    return ", ".join(["%s"] * len(values))


def tables_sql(where: str) -> str:
    return f"""
SELECT s.name AS schema_name,
       o.name AS table_name,
       {TABLE_TYPE},
       {ROW_ESTIMATE},
       CAST(ep.value AS nvarchar(4000)) AS table_comment
FROM sys.objects AS o
JOIN sys.schemas AS s ON s.schema_id = o.schema_id
LEFT JOIN sys.extended_properties AS ep
       ON ep.class = 1 AND ep.major_id = o.object_id AND ep.minor_id = 0
      AND ep.name = 'MS_Description'
WHERE o.type IN ('U', 'V') AND o.is_ms_shipped = 0 AND {where}
ORDER BY s.name, o.name
"""


def columns_sql(where: str) -> str:
    return f"""
SELECT s.name AS schema_name,
       o.name AS table_name,
       c.name AS column_name,
       t.name AS type_name,
       c.max_length AS max_length,
       c.precision AS precision,
       c.scale AS scale,
       c.is_nullable AS is_nullable,
       CAST(ep.value AS nvarchar(4000)) AS column_comment
FROM sys.columns AS c
JOIN sys.objects AS o ON o.object_id = c.object_id
JOIN sys.schemas AS s ON s.schema_id = o.schema_id
JOIN sys.types AS t ON t.user_type_id = c.user_type_id
LEFT JOIN sys.extended_properties AS ep
       ON ep.class = 1 AND ep.major_id = c.object_id AND ep.minor_id = c.column_id
      AND ep.name = 'MS_Description'
WHERE o.type IN ('U', 'V') AND o.is_ms_shipped = 0 AND {where}
ORDER BY s.name, o.name, c.column_id
"""


def constraints_sql(where: str) -> str:
    return f"""
SELECT s.name AS schema_name, o.name AS table_name, 'PRIMARY KEY' AS kind,
       c.name AS column_name, NULL AS ref_schema, NULL AS ref_table,
       NULL AS ref_column, i.name AS constraint_name, ic.key_ordinal AS position
FROM sys.indexes AS i
JOIN sys.index_columns AS ic
  ON ic.object_id = i.object_id AND ic.index_id = i.index_id
JOIN sys.columns AS c ON c.object_id = ic.object_id AND c.column_id = ic.column_id
JOIN sys.objects AS o ON o.object_id = i.object_id
JOIN sys.schemas AS s ON s.schema_id = o.schema_id
WHERE i.is_primary_key = 1 AND {where}
UNION ALL
SELECT s.name, o.name, 'FOREIGN KEY', pc.name, rs.name, ro.name, rc.name,
       fk.name, fkc.constraint_column_id
FROM sys.foreign_key_columns AS fkc
JOIN sys.foreign_keys AS fk ON fk.object_id = fkc.constraint_object_id
JOIN sys.objects AS o ON o.object_id = fkc.parent_object_id
JOIN sys.schemas AS s ON s.schema_id = o.schema_id
JOIN sys.columns AS pc
  ON pc.object_id = fkc.parent_object_id AND pc.column_id = fkc.parent_column_id
JOIN sys.objects AS ro ON ro.object_id = fkc.referenced_object_id
JOIN sys.schemas AS rs ON rs.schema_id = ro.schema_id
JOIN sys.columns AS rc
  ON rc.object_id = fkc.referenced_object_id
 AND rc.column_id = fkc.referenced_column_id
WHERE {where}
ORDER BY schema_name, table_name, constraint_name, position
"""


RELATION_INFO_SQL = f"""
SELECT {TABLE_TYPE},
       {ROW_ESTIMATE}
FROM sys.objects AS o
JOIN sys.schemas AS s ON s.schema_id = o.schema_id
WHERE o.type IN ('U', 'V') AND s.name = %s AND o.name = %s
"""
