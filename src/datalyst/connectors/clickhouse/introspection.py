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


def tables_sql(databases: Sequence[str], tables: Sequence[TableRef] | None) -> str:
    """No databases: all but the system's own. No list of tables: all of them."""
    return f"""
SELECT database, name, engine, comment, total_rows, sorting_key
FROM system.tables
WHERE NOT is_temporary AND NOT startsWith(name, '.')
  AND engine NOT IN ({_literals(QUEUE_ENGINES)}) AND {_table_condition("name", databases, tables)}
ORDER BY database, name
"""


def columns_sql(databases: Sequence[str], tables: Sequence[TableRef] | None) -> str:
    """For the same tables as ``tables_sql``."""
    return _columns_where(_table_condition("table", databases, tables))


def columns_of_table_sql(table: TableRef) -> str:
    return _columns_where(
        f"database = {literal(table.schema_name)} AND table = {literal(table.name)}"
    )


def _columns_where(condition: str) -> str:
    return f"""
SELECT database, table, name, type, comment, default_kind
FROM system.columns
WHERE default_kind != 'EPHEMERAL' AND {condition}
ORDER BY database, table, position
"""


def _table_condition(
    name_column: str, databases: Sequence[str], tables: Sequence[TableRef] | None
) -> str:
    """A condition; ``name_column`` is the one that holds the table's name."""
    if databases:
        condition = f"database IN ({_literals(databases)})"
    else:
        condition = f"database NOT IN ({_literals(SYSTEM_DATABASES)})"
    if tables is None:
        return condition
    pairs = ", ".join(
        f"({_literals([table.schema_name, table.name])})" for table in tables
    )
    return f"{condition} AND (database, {name_column}) IN ({pairs})"


def _literals(values: Iterable[str]) -> str:
    return ", ".join(map(literal, values))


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
    if not sorting_key:
        return []
    names = [part.strip().strip("`") for part in sorting_key.split(",")]
    return names if set(names) <= set(columns) else []


def build_schema(tables: Iterable[Row], columns: Iterable[Row]) -> DataSchema:
    columns_by_table: dict[tuple[str, str], list[Row]] = {}
    for column in columns:
        table_key = (column["database"], column["table"])
        columns_by_table.setdefault(table_key, []).append(column)
    return DataSchema(
        tables=[
            _build_table(
                table, columns_by_table.get((table["database"], table["name"]), [])
            )
            for table in tables
        ]
    )


def _build_table(table: Row, columns: list[Row]) -> Table:
    primary_key = []
    if ONE_ROW_PER_KEY.search(table["engine"]):
        names = [column["name"] for column in columns]
        primary_key = key_columns(table["sorting_key"], names)
    return Table(
        schema_name=table["database"],
        name=table["name"],
        kind=TABLE_KINDS.get(table["engine"], TableKind.TABLE),
        row_estimate=table["total_rows"],
        description=table["comment"] or None,
        primary_key=primary_key,
        columns=[_build_column(column) for column in columns],
    )


def _build_column(column: Row) -> Column:
    _, nullable = unwrap(column["type"])
    return Column(
        name=column["name"],
        data_type=shown_type(column["type"]),
        nullable=nullable,
        description=column["comment"] or None,
    )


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
