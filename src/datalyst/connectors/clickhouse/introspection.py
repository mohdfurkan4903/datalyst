"""Reading a ClickHouse server's tables and columns from its system tables,
which list only what the user may read.

ClickHouse has no foreign keys, and its PRIMARY KEY is only a sort order: rows
may repeat it. A key is reported as one only for the table engines that keep a
single row per key; for others ``ClickHouseDataSource.column_stats`` finds out
which columns are unique.
"""

import hashlib
import re
from collections.abc import Iterable, Sequence
from typing import Any

from datalyst.core.models import (
    Column,
    DataSchema,
    Table,
    TableFingerprint,
    TableKind,
    TableRef,
)

SYSTEM_DATABASES = ("system", "information_schema", "INFORMATION_SCHEMA")
MAX_TABLES_PER_QUERY = 1000
# Reading from these takes messages off a queue.
QUEUE_ENGINES = ("Kafka", "RabbitMQ", "NATS", "S3Queue", "AzureQueue", "FileLog")
TABLE_KINDS = {
    "View": TableKind.VIEW,
    "LiveView": TableKind.VIEW,
    "WindowView": TableKind.VIEW,
    "MaterializedView": TableKind.MATERIALIZED_VIEW,
}
# Engines that keep one row per sorting key (once FINAL merges the versions).
# Replicated and cloud variants have these names in theirs.
ONE_ROW_PER_KEY = re.compile("Replacing|Collapsing|Summing|Aggregating|Coalescing")
LONGEST_TYPE = 200

Row = dict[str, Any]


def literal(value: str) -> str:
    return "'" + value.replace("\\", "\\\\").replace("'", "\\'") + "'"


def scope(
    table_column: str, databases: Sequence[str], tables: Sequence[TableRef] | None
) -> str:
    """A WHERE clause on ``database`` and the column holding the table's name."""
    if databases:
        clause = f"database IN ({', '.join(map(literal, databases))})"
    else:
        clause = f"database NOT IN ({', '.join(map(literal, SYSTEM_DATABASES))})"
    if tables is not None:
        pairs = ", ".join(
            f"({literal(t.schema_name)}, {literal(t.name)})" for t in tables
        )
        clause += f" AND (database, {table_column}) IN ({pairs})"
    return clause


def tables_sql(where: str) -> str:
    return f"""
SELECT database, name, engine, comment, total_rows, sorting_key
FROM system.tables
WHERE NOT is_temporary AND NOT startsWith(name, '.')
  AND engine NOT IN ({", ".join(map(literal, QUEUE_ENGINES))}) AND {where}
ORDER BY database, name
"""


def columns_sql(where: str) -> str:
    return f"""
SELECT database, table, name, type, comment, default_kind
FROM system.columns
WHERE default_kind != 'EPHEMERAL' AND {where}
ORDER BY database, table, position
"""


def unwrap(data_type: str) -> tuple[str, bool]:
    """The type without LowCardinality(...) and Nullable(...), which only say
    how it is stored, and whether it can be NULL."""
    nullable = False
    while wrapped := re.fullmatch(
        r"(LowCardinality|Nullable)\((.*)\)", data_type, re.DOTALL
    ):
        nullable = nullable or wrapped[1] == "Nullable"
        data_type = wrapped[2]
    return data_type, nullable


def shown_type(data_type: str) -> str:
    plain, _ = unwrap(data_type)
    # An enum lists all its values; the ones in use are profiled anyway.
    return plain if len(plain) <= LONGEST_TYPE else plain.split("(")[0]


def key_columns(sorting_key: str, columns: Iterable[str]) -> list[str]:
    """The sorting key's columns, or none when it has expressions in it."""
    known = set(columns)
    names = [part.strip().strip("`") for part in sorting_key.split(",")]
    return names if sorting_key and all(name in known for name in names) else []


def build_schema(tables: Iterable[Row], columns: Iterable[Row]) -> DataSchema:
    by_table: dict[tuple[str, str], list[Row]] = {}
    for row in columns:
        by_table.setdefault((row["database"], row["table"]), []).append(row)
    found = []
    for row in tables:
        own = by_table.get((row["database"], row["name"]), [])
        found.append(
            Table(
                schema_name=row["database"],
                name=row["name"],
                kind=TABLE_KINDS.get(row["engine"], TableKind.TABLE),
                row_estimate=row["total_rows"],
                description=row["comment"] or None,
                primary_key=key_columns(row["sorting_key"], [c["name"] for c in own])
                if ONE_ROW_PER_KEY.search(row["engine"])
                else [],
                columns=[
                    Column(
                        name=column["name"],
                        data_type=shown_type(column["type"]),
                        nullable=unwrap(column["type"])[1],
                        description=column["comment"] or None,
                    )
                    for column in own
                ],
            )
        )
    return DataSchema(tables=found)


def build_fingerprints(
    tables: Iterable[Row], columns: Iterable[Row]
) -> list[TableFingerprint]:
    return [
        TableFingerprint(
            table=TableRef(schema_name=table.schema_name, name=table.name),
            kind=table.kind,
            fingerprint=hashlib.md5(
                table.model_dump_json(exclude={"row_estimate"}).encode()
            ).hexdigest(),
            row_estimate=table.row_estimate,
        )
        for table in build_schema(tables, columns).tables
    ]
