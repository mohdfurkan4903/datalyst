"""Datalyst's description of the tables, from the rows of the catalog's queries."""

import hashlib
from collections import defaultdict
from typing import Any, NamedTuple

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

Row = dict[str, Any]


class Catalog(NamedTuple):
    tables: list[Row]
    columns: list[Row]
    constraints: list[Row]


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


def build_fingerprints(catalog: Catalog) -> list[TableFingerprint]:
    columns: dict[tuple[str, str], list[str]] = defaultdict(list)
    for row in catalog.columns:
        columns[_table_key(row)].append(_column_text(row))
    constraints: dict[tuple[str, str], list[str]] = defaultdict(list)
    for row in catalog.constraints:
        constraints[_table_key(row)].append(_constraint_text(row))
    return [
        TableFingerprint(
            table=TableRef(schema_name=row["schema_name"], name=row["table_name"]),
            kind=TABLE_KINDS[row["table_type"]],
            fingerprint=_fingerprint(
                row["table_comment"] or "",
                ",".join(columns[_table_key(row)]),
                ",".join(sorted(constraints[_table_key(row)])),
            ),
            row_estimate=_row_estimate(row),
        )
        for row in catalog.tables
    ]


def build_schema(catalog: Catalog) -> DataSchema:
    tables = {
        _table_key(row): Table(
            schema_name=row["schema_name"],
            name=row["table_name"],
            kind=TABLE_KINDS[row["table_type"]],
            row_estimate=_row_estimate(row),
            description=row["table_comment"] or None,
        )
        for row in catalog.tables
    }
    for row in catalog.columns:
        if table := tables.get(_table_key(row)):
            table.columns.append(
                Column(
                    name=row["column_name"],
                    data_type=column_type(row),
                    nullable=row["nullable"] == "Y",
                    description=row["column_comment"] or None,
                )
            )
    for row in catalog.constraints:
        if table := tables.get(_table_key(row)):
            _add_constraint(table, row)
    return DataSchema(tables=list(tables.values()))


def _add_constraint(table: Table, row: Row) -> None:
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


# WARNING: fingerprints are saved. Any change to these texts makes every table
# look altered at the next sync.
def _fingerprint(comment: str, columns: str, constraints: str) -> str:
    return hashlib.md5(f"{comment}|{columns}|{constraints}".encode()).hexdigest()


def _column_text(row: Row) -> str:
    return (
        f"{row['column_name']}:{column_type(row)}:{row['nullable']}:"
        f"{row['column_comment'] or ''}"
    )


def _constraint_text(row: Row) -> str:
    parts = ("kind", "column_name", "ref_schema", "ref_table", "ref_column")
    return ":".join(str(row[part]) for part in parts)


def _table_key(row: Row) -> tuple[str, str]:
    return row["schema_name"], row["table_name"]


def _row_estimate(row: Row) -> int | None:
    return None if row["row_estimate"] is None else int(row["row_estimate"])
