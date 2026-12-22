"""Reading a SQL Server database's tables, columns, keys and comments.

Everything comes from the ``sys`` catalog views of the connected database,
which list only what the login may see. Comments are the ``MS_Description``
extended properties that SQL Server Management Studio and most modelling
tools write. Row counts come from ``sys.partitions``, readable without the
VIEW DATABASE STATE permission.
"""

import hashlib
from collections.abc import Iterable, Sequence
from typing import Any

from datalyst.core.models import (
    Column,
    DataSchema,
    ForeignKey,
    Table,
    TableFingerprint,
    TableKind,
    TableRef,
)

SYSTEM_SCHEMAS = ("sys", "INFORMATION_SCHEMA", "guest")
TABLE_KINDS = {"TABLE": TableKind.TABLE, "VIEW": TableKind.VIEW}
# SQL Server takes at most 2100 parameters a query; stay well below.
MAX_TABLES_PER_QUERY = 400

Row = dict[str, Any]

_SIZED = {"char", "varchar", "binary", "varbinary"}
_UNICODE = {"nchar", "nvarchar"}
_SCALED = {"decimal", "numeric"}
_FRACTIONAL = {"datetime2", "datetimeoffset", "time"}


def scope(
    schemas: Sequence[str], tables: Sequence[TableRef] | None
) -> tuple[str, list[str]]:
    """A WHERE clause on ``s.name`` (schema) and ``o.name`` (table)."""
    if schemas:
        marks = ", ".join(["%s"] * len(schemas))
        clause, params = f"s.name IN ({marks})", list(schemas)
    else:
        marks = ", ".join(["%s"] * len(SYSTEM_SCHEMAS))
        clause, params = f"s.name NOT IN ({marks})", list(SYSTEM_SCHEMAS)
    if tables is not None:
        # A list of rows, not hundreds of ORs: SQL Server takes seconds to plan
        # those. OBJECT_ID avoids comparing names of different collations.
        wanted = ", ".join(["(%s, %s)"] * len(tables))
        clause += (
            " AND o.object_id IN (SELECT OBJECT_ID(QUOTENAME(w.s) + N'.' + "
            f"QUOTENAME(w.t)) FROM (VALUES {wanted}) AS w(s, t))"
        )
        params += [part for t in tables for part in (t.schema_name, t.name)]
    return clause, params


def tables_sql(where: str) -> str:
    return f"""
SELECT s.name AS schema_name,
       o.name AS table_name,
       CASE o.type WHEN 'U' THEN 'TABLE' ELSE 'VIEW' END AS table_type,
       (SELECT SUM(p.rows) FROM sys.partitions AS p
        WHERE p.object_id = o.object_id AND p.index_id IN (0, 1)) AS row_estimate,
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


RELATION_INFO_SQL = """
SELECT CASE o.type WHEN 'U' THEN 'TABLE' ELSE 'VIEW' END AS table_type,
       (SELECT SUM(p.rows) FROM sys.partitions AS p
        WHERE p.object_id = o.object_id AND p.index_id IN (0, 1)) AS row_estimate
FROM sys.objects AS o
JOIN sys.schemas AS s ON s.schema_id = o.schema_id
WHERE o.type IN ('U', 'V') AND s.name = %s AND o.name = %s
"""


def column_type(row: Row) -> str:
    """The type as written in a CREATE TABLE: nvarchar(50), decimal(10,2)..."""
    name = str(row["type_name"])
    lowered = name.lower()
    length = row["max_length"]
    if lowered in _SIZED | _UNICODE:
        if length == -1:
            return f"{name}(max)"
        return f"{name}({length // 2 if lowered in _UNICODE else length})"
    if lowered in _SCALED:
        return f"{name}({row['precision']},{row['scale']})"
    if lowered in _FRACTIONAL:
        return f"{name}({row['scale']})"
    return name


def build_fingerprints(
    tables: Iterable[Row], columns: Iterable[Row], constraints: Iterable[Row]
) -> list[TableFingerprint]:
    column_text: dict[tuple[str, str], list[str]] = {}
    for row in columns:
        column_text.setdefault((row["schema_name"], row["table_name"]), []).append(
            ":".join(
                [
                    row["column_name"],
                    column_type(row),
                    "YES" if row["is_nullable"] else "NO",
                    row["column_comment"] or "",
                ]
            )
        )
    constraint_text: dict[tuple[str, str], list[str]] = {}
    for row in constraints:
        constraint_text.setdefault((row["schema_name"], row["table_name"]), []).append(
            ":".join(
                str(row[name])
                for name in (
                    "kind",
                    "column_name",
                    "ref_schema",
                    "ref_table",
                    "ref_column",
                )
            )
        )

    fingerprints = []
    for row in tables:
        key = (row["schema_name"], row["table_name"])
        digest = hashlib.md5(
            "|".join(
                [
                    row["table_comment"] or "",
                    ",".join(column_text.get(key, [])),
                    ",".join(sorted(constraint_text.get(key, []))),
                ]
            ).encode()
        ).hexdigest()
        fingerprints.append(
            TableFingerprint(
                table=TableRef(schema_name=key[0], name=key[1]),
                kind=TABLE_KINDS[row["table_type"]],
                fingerprint=digest,
                row_estimate=_estimate(row),
            )
        )
    return fingerprints


def build_schema(
    tables: Iterable[Row], columns: Iterable[Row], constraints: Iterable[Row]
) -> DataSchema:
    found: dict[tuple[str, str], Table] = {}
    for row in tables:
        found[(row["schema_name"], row["table_name"])] = Table(
            schema_name=row["schema_name"],
            name=row["table_name"],
            kind=TABLE_KINDS[row["table_type"]],
            row_estimate=_estimate(row),
            description=row["table_comment"] or None,
        )
    for row in columns:
        table = found.get((row["schema_name"], row["table_name"]))
        if table is not None:
            table.columns.append(
                Column(
                    name=row["column_name"],
                    data_type=column_type(row),
                    nullable=bool(row["is_nullable"]),
                    description=row["column_comment"] or None,
                )
            )
    for row in constraints:
        table = found.get((row["schema_name"], row["table_name"]))
        if table is None:
            continue
        if row["kind"] == "PRIMARY KEY":
            table.primary_key.append(row["column_name"])
        else:
            table.foreign_keys.append(
                ForeignKey(
                    column=row["column_name"],
                    references_table=f"{row['ref_schema']}.{row['ref_table']}",
                    references_column=row["ref_column"],
                )
            )
    return DataSchema(tables=list(found.values()))


def _estimate(row: Row) -> int | None:
    if row["table_type"] != "TABLE" or row["row_estimate"] is None:
        return None
    return int(row["row_estimate"])
