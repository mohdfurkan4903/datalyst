"""Reading an Oracle database's tables, columns, keys and comments.

Everything comes from the ``ALL_`` dictionary views, which list only what the
user may read. Row counts are the optimizer's (``NUM_ROWS``): absent until
statistics are gathered, which Oracle does by itself every night.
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

TABLE_KINDS = {
    "TABLE": TableKind.TABLE,
    "VIEW": TableKind.VIEW,
    "MATERIALIZED VIEW": TableKind.MATERIALIZED_VIEW,
}
# An IN list takes at most 1000 items.
MAX_TABLES_PER_QUERY = 400

Row = dict[str, Any]
Params = dict[str, Any]

# Tables Oracle makes for its own features inside a user's schema: the recycle
# bin, materialized view logs, text indexes, queues.
_INTERNAL = " AND ".join(
    f"t.table_name NOT LIKE '{prefix}%'"
    for prefix in ("BIN$", "MLOG$", "RUPD$", "DR$", "AQ$", "SYS_IOT_OVER")
)


def schema_name(name: str) -> str:
    """The name as Oracle keeps it: upper case, unless it was given in mixed
    case, which only a quoted name can have."""
    return name.upper() if name == name.lower() else name


def scope(
    alias: str, schemas: Sequence[str], tables: Sequence[TableRef] | None
) -> tuple[str, Params]:
    """A WHERE clause on the ``owner`` and ``table_name`` of ``alias``."""
    params: Params = {}
    if schemas:
        for i, name in enumerate(schemas):
            params[f"s{i}"] = schema_name(name)
        clause = f"{alias}.owner IN ({', '.join(f':{p}' for p in params)})"
    else:
        clause = (
            f"{alias}.owner IN "
            "(SELECT username FROM all_users WHERE oracle_maintained = 'N')"
        )
    if tables is not None:
        pairs = []
        for i, table in enumerate(tables):
            params[f"o{i}"], params[f"t{i}"] = table.schema_name, table.name
            pairs.append(f"(:o{i}, :t{i})")
        clause += f" AND ({alias}.owner, {alias}.table_name) IN ({', '.join(pairs)})"
    return clause, params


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
WHERE {_INTERNAL} AND {where}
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


def column_type(row: Row) -> str:
    """The type as written in a CREATE TABLE, in lower case: varchar2(50),
    number(10,2), timestamp(6)..."""
    name = str(row["data_type"]).lower()
    precision, scale = row["data_precision"], row["data_scale"]
    if name in ("varchar2", "nvarchar2", "char", "nchar"):
        return f"{name}({row['char_length']})"
    if name == "raw":
        return f"raw({row['data_length']})"
    if name == "number":
        if precision is None:
            return "integer" if scale == 0 else "number"
        return f"number({precision},{scale})" if scale else f"number({precision})"
    return name


def build_fingerprints(
    tables: Iterable[Row], columns: Iterable[Row], constraints: Iterable[Row]
) -> list[TableFingerprint]:
    details: dict[tuple[str, str], list[str]] = {}
    for row in columns:
        details.setdefault(_key(row), []).append(
            f"{row['column_name']}:{column_type(row)}:{row['nullable']}:"
            f"{row['column_comment'] or ''}"
        )
    keys: dict[tuple[str, str], list[str]] = {}
    for row in constraints:
        keys.setdefault(_key(row), []).append(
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
    return [
        TableFingerprint(
            table=TableRef(schema_name=row["schema_name"], name=row["table_name"]),
            kind=TABLE_KINDS[row["table_type"]],
            fingerprint=hashlib.md5(
                "|".join(
                    [
                        row["table_comment"] or "",
                        ",".join(details.get(_key(row), [])),
                        ",".join(sorted(keys.get(_key(row), []))),
                    ]
                ).encode()
            ).hexdigest(),
            row_estimate=_estimate(row),
        )
        for row in tables
    ]


def build_schema(
    tables: Iterable[Row], columns: Iterable[Row], constraints: Iterable[Row]
) -> DataSchema:
    found = {
        _key(row): Table(
            schema_name=row["schema_name"],
            name=row["table_name"],
            kind=TABLE_KINDS[row["table_type"]],
            row_estimate=_estimate(row),
            description=row["table_comment"] or None,
        )
        for row in tables
    }
    for row in columns:
        if table := found.get(_key(row)):
            table.columns.append(
                Column(
                    name=row["column_name"],
                    data_type=column_type(row),
                    nullable=row["nullable"] == "Y",
                    description=row["column_comment"] or None,
                )
            )
    for row in constraints:
        table = found.get(_key(row))
        if table is None:
            continue
        if row["kind"] == "PRIMARY KEY":
            table.primary_key.append(row["column_name"])
        elif row["ref_table"]:  # absent when the user can't see the other table
            table.foreign_keys.append(
                ForeignKey(
                    column=row["column_name"],
                    references_table=f"{row['ref_schema']}.{row['ref_table']}",
                    references_column=row["ref_column"],
                )
            )
    return DataSchema(tables=list(found.values()))


def _key(row: Row) -> tuple[str, str]:
    return row["schema_name"], row["table_name"]


def _estimate(row: Row) -> int | None:
    return None if row["row_estimate"] is None else int(row["row_estimate"])
