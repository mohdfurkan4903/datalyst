"""Datalyst's description of the tables, from the rows of the catalog's queries."""

import hashlib
import re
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

SAMPLE_MAX_LENGTH = 64
SAMPLE_MAX_VALUES = 25

TABLE_KINDS = {"BASE TABLE": TableKind.TABLE, "VIEW": TableKind.VIEW}

Row = dict[str, Any]

_ENUM = re.compile(r"^(?:enum|set)\((.*)\)$", re.IGNORECASE | re.DOTALL)
_ENUM_VALUE = re.compile(r"'((?:[^']|'')*)'")


class Catalog(NamedTuple):
    tables: list[Row]
    columns: list[Row]
    constraints: list[Row]


class Relation(NamedTuple):
    kind: TableKind
    row_estimate: int | None


def build_relation(row: Row) -> Relation:
    return Relation(TABLE_KINDS[row["table_type"]], _row_estimate(row))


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
                _table_comment(row) or "",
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
            description=_table_comment(row),
        )
        for row in catalog.tables
    }
    for row in catalog.columns:
        if table := tables.get(_table_key(row)):
            table.columns.append(
                Column(
                    name=row["column_name"],
                    data_type=row["column_type"],
                    nullable=row["is_nullable"] == "YES",
                    description=row["column_comment"] or None,
                    sample_values=enum_values(row["column_type"]),
                )
            )
    for row in catalog.constraints:
        if table := tables.get(_table_key(row)):
            _add_constraint(table, row)
    return DataSchema(tables=list(tables.values()))


def enum_values(column_type: str) -> list[str]:
    """The allowed values of an ENUM or SET column, which are a free list of examples."""
    match = _ENUM.match(column_type.strip())
    if not match:
        return []
    values = [
        quoted.replace("''", "'") for quoted in _ENUM_VALUE.findall(match.group(1))
    ]
    if len(values) > SAMPLE_MAX_VALUES:
        return []
    return [value for value in values if len(value) <= SAMPLE_MAX_LENGTH]


def _add_constraint(table: Table, row: Row) -> None:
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


# WARNING: fingerprints are saved. Any change to these texts makes every table
# look altered at the next sync.
def _fingerprint(comment: str, columns: str, constraints: str) -> str:
    return hashlib.md5(f"{comment}|{columns}|{constraints}".encode()).hexdigest()


def _column_text(row: Row) -> str:
    return (
        f"{row['column_name']}:{row['column_type']}:{row['is_nullable']}:"
        f"{row['column_comment'] or ''}"
    )


def _constraint_text(row: Row) -> str:
    parts = ("kind", "column_name", "ref_schema", "ref_table", "ref_column")
    return ":".join(str(row[part]) for part in parts)


def _table_key(row: Row) -> tuple[str, str]:
    return row["schema_name"], row["table_name"]


def _table_comment(row: Row) -> str | None:
    if row["table_type"] == "VIEW":
        return None  # MySQL fills the comment of a view with the word VIEW
    return row["table_comment"] or None


def _row_estimate(row: Row) -> int | None:
    return None if row["row_estimate"] is None else int(row["row_estimate"])
