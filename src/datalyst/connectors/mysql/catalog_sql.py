from collections.abc import Sequence

from datalyst.core.models import TableRef

SYSTEM_SCHEMAS = ("information_schema", "mysql", "performance_schema", "sys")


def tables_filter(
    schemas: Sequence[str], tables: Sequence[TableRef] | None
) -> tuple[str, list[str]]:
    """A WHERE clause limiting a query to the wanted tables, and its parameters."""
    if schemas:
        clause = f"TABLE_SCHEMA IN ({_placeholders('%s', len(schemas))})"
        parameters = list(schemas)
    else:
        clause = f"TABLE_SCHEMA NOT IN ({_placeholders('%s', len(SYSTEM_SCHEMAS))})"
        parameters = list(SYSTEM_SCHEMAS)
    if tables is not None:
        pairs = _placeholders("(%s, %s)", len(tables))
        clause += f" AND (TABLE_SCHEMA, TABLE_NAME) IN ({pairs})"
        for table in tables:
            parameters += [table.schema_name, table.name]
    return clause, parameters


def _placeholders(placeholder: str, count: int) -> str:
    return ", ".join([placeholder] * count)


def tables_sql(where: str) -> str:
    return f"""
SELECT TABLE_SCHEMA AS schema_name,
       TABLE_NAME AS table_name,
       TABLE_TYPE AS table_type,
       TABLE_ROWS AS row_estimate,
       TABLE_COMMENT AS table_comment
FROM information_schema.TABLES
WHERE TABLE_TYPE IN ('BASE TABLE', 'VIEW') AND {where}
ORDER BY TABLE_SCHEMA, TABLE_NAME
"""


def columns_sql(where: str) -> str:
    return f"""
SELECT TABLE_SCHEMA AS schema_name,
       TABLE_NAME AS table_name,
       COLUMN_NAME AS column_name,
       COLUMN_TYPE AS column_type,
       IS_NULLABLE AS is_nullable,
       COLUMN_COMMENT AS column_comment
FROM information_schema.COLUMNS
WHERE {where}
ORDER BY TABLE_SCHEMA, TABLE_NAME, ORDINAL_POSITION
"""


def constraints_sql(where: str) -> str:
    return f"""
SELECT TABLE_SCHEMA AS schema_name,
       TABLE_NAME AS table_name,
       CASE WHEN CONSTRAINT_NAME = 'PRIMARY'
            THEN 'PRIMARY KEY' ELSE 'FOREIGN KEY' END AS kind,
       COLUMN_NAME AS column_name,
       REFERENCED_TABLE_SCHEMA AS ref_schema,
       REFERENCED_TABLE_NAME AS ref_table,
       REFERENCED_COLUMN_NAME AS ref_column
FROM information_schema.KEY_COLUMN_USAGE
WHERE (CONSTRAINT_NAME = 'PRIMARY' OR REFERENCED_TABLE_NAME IS NOT NULL)
  AND {where}
ORDER BY TABLE_SCHEMA, TABLE_NAME, CONSTRAINT_NAME, ORDINAL_POSITION
"""


RELATION_INFO_SQL = """
SELECT TABLE_TYPE AS table_type, TABLE_ROWS AS row_estimate
FROM information_schema.TABLES
WHERE TABLE_SCHEMA = %s AND TABLE_NAME = %s
"""
