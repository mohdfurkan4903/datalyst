"""Datalyst's description of the tables, from the rows of the catalog's queries."""

from collections.abc import Iterable
from typing import Any, NamedTuple

from datalyst.core.models import (
    Column,
    ColumnStats,
    DataSchema,
    ForeignKey,
    Table,
    TableFingerprint,
    TableKind,
    TableRef,
)

SAMPLE_MAX_LENGTH = 64
SAMPLE_CATEGORIES = frozenset({"S", "E"})  # string and enum types

RELATION_KINDS = {
    "r": TableKind.TABLE,
    "p": TableKind.TABLE,
    "v": TableKind.VIEW,
    "m": TableKind.MATERIALIZED_VIEW,
}

Row = dict[str, Any]


class Catalog(NamedTuple):
    columns: list[Row]
    constraints: list[Row]
    sample_values: list[Row]


class Relation(NamedTuple):
    kind: TableKind
    row_estimate: int | None


def build_relation(row: Row) -> Relation:
    return Relation(RELATION_KINDS[row["relkind"]], row["row_estimate"])


def build_fingerprints(rows: Iterable[Row]) -> list[TableFingerprint]:
    return [
        TableFingerprint(
            table=TableRef(schema_name=row["schema_name"], name=row["name"]),
            kind=RELATION_KINDS[row["relkind"]],
            fingerprint=row["fingerprint"],
            row_estimate=row["row_estimate"],
        )
        for row in rows
    ]


def build_schema(catalog: Catalog) -> DataSchema:
    tables: dict[tuple[str, str], Table] = {}
    columns_with_samples: dict[tuple[str, str, str], Column] = {}
    for row in catalog.columns:
        key = _table_key(row)
        if key not in tables:
            tables[key] = _build_table(row)
        column = _build_column(row)
        tables[key].columns.append(column)
        if row["type_category"] in SAMPLE_CATEGORIES:
            columns_with_samples[*key, column.name] = column
    for row in catalog.constraints:
        if table := tables.get(_table_key(row)):
            _add_constraint(table, row)
    for row in catalog.sample_values:
        if column := columns_with_samples.get((*_table_key(row), row["column_name"])):
            column.sample_values = [
                value
                for value in row["common_values"]
                if len(value) <= SAMPLE_MAX_LENGTH
            ]
    return DataSchema(tables=list(tables.values()))


def build_column_stats(
    rows: Iterable[Row], row_estimate: int | None
) -> list[ColumnStats]:
    """``rows`` can hold a column twice: for a table with its partitions, which
    comes first and counts, and for the table alone."""
    statistics: dict[str, ColumnStats] = {}
    for row in rows:
        name = row["column_name"]
        if name in statistics:
            continue
        statistics[name] = ColumnStats(
            column=name,
            null_fraction=row["null_fraction"],
            distinct=_distinct_count(row["distinct_estimate"], row_estimate),
            common_values=row["common_values"] or [],
            common_frequencies=row["common_frequencies"] or [],
            histogram_bounds=row["histogram_bounds"] or [],
            average_width=row["average_width"],
            correlation=row["correlation"],
        )
    return list(statistics.values())


def _table_key(row: Row) -> tuple[str, str]:
    return row["schema_name"], row["table_name"]


def _build_table(row: Row) -> Table:
    return Table(
        schema_name=row["schema_name"],
        name=row["table_name"],
        kind=RELATION_KINDS[row["relkind"]],
        row_estimate=row["row_estimate"],
        description=row["table_comment"],
    )


def _build_column(row: Row) -> Column:
    return Column(
        name=row["column_name"],
        data_type=row["data_type"],
        nullable=row["nullable"],
        description=row["column_comment"],
    )


def _add_constraint(table: Table, row: Row) -> None:
    if row["kind"] == "PRIMARY KEY":
        table.primary_key.append(row["column_name"])
    elif row["ref_table"] and row["ref_column"]:
        table.foreign_keys.append(
            ForeignKey(
                column=row["column_name"],
                references_table=f"{row['ref_schema']}.{row['ref_table']}",
                references_column=row["ref_column"],
            )
        )


def _distinct_count(estimate: float | None, row_estimate: int | None) -> float | None:
    """PostgreSQL gives a count, or below zero the share of the rows that differ."""
    if estimate is None or estimate >= 0:
        return estimate
    return round(-estimate * row_estimate) if row_estimate else None
