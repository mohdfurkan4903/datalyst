"""What the model gets to see of a table. The policy decides how much: names and
types, also statistics, or also rows."""

from collections.abc import Sequence
from typing import Any

from datalyst.core.models import (
    Column,
    ColumnProfile,
    LLMDataPolicy,
    QueryResult,
    Table,
    ValueCount,
)
from datalyst.enrichment.short_text import shorten

CELL_MAX_LENGTH = 40
VALUES_SHOWN = 10


def render_evidence(
    table: Table,
    columns: Sequence[Column],
    incoming: Sequence[str],
    policy: LLMDataPolicy,
    sample: QueryResult | None = None,
) -> str:
    lines = [_table_line(table)]
    if table.description:
        lines.append(f"Existing comment: {table.description}")
    lines.append("Columns:")
    lines += [f"- {_column_line(table, column, policy)}" for column in columns]
    if incoming:
        lines.append("Referenced by: " + ", ".join(sorted(incoming)))
    if policy == LLMDataPolicy.ROWS and sample and sample.rows:
        lines += _sample_lines(columns, sample)
    return "\n".join(lines)


def _table_line(table: Table) -> str:
    kind = table.kind.value.replace("_", " ")
    if table.row_estimate is None:
        return f"Table: {table.qualified_name} ({kind})"
    return f"Table: {table.qualified_name} ({kind}, about {table.row_estimate} rows)"


def _column_line(table: Table, column: Column, policy: LLMDataPolicy) -> str:
    profile = column.profile or ColumnProfile()
    is_in_primary_key = column.name in table.primary_key
    facts = [f"{column.name} {column.data_type}"]
    if is_in_primary_key:
        facts.append("primary key")
    if target := _join_target(table, column):
        facts.append(f"joins {target}")
    if column.description:
        facts.append(f"comment: {column.description}")
    if profile.semantic_type:
        facts.append(_meaning(profile))
    if profile.unique and not is_in_primary_key:
        facts.append("unique")
    if policy != LLMDataPolicy.NAMES:
        facts += _statistics(profile)
    return ", ".join(facts)


def _join_target(table: Table, column: Column) -> str | None:
    targets = {
        link.column: f"{link.references_table}.{link.references_column}"
        for link in table.foreign_keys
    }
    return targets.get(column.name)


def _meaning(profile: ColumnProfile) -> str:
    kind = profile.semantic_type.value.replace("_", " ")
    return f"{kind} {profile.format}" if profile.format else kind


def _statistics(profile: ColumnProfile) -> list[str]:
    facts = []
    if profile.null_fraction:
        facts.append(f"{profile.null_fraction:.0%} empty")
    if profile.distinct_count is not None:
        facts.append(f"{profile.distinct_count:.0f} distinct")
    if profile.min_value is not None:
        facts.append(f"range {profile.min_value}..{profile.max_value}")
    if profile.top_values:
        facts.append("values: " + _shares(profile.top_values))
    elif profile.examples:
        facts.append("examples: " + ", ".join(map(_cell, profile.examples)))
    if profile.json_keys:
        facts.append("JSON keys: " + ", ".join(profile.json_keys))
    return facts


def _shares(top_values: list[ValueCount]) -> str:
    total = sum(top.count for top in top_values) or 1
    return ", ".join(
        f"{_cell(top.value)} ({top.count / total:.0%})"
        for top in top_values[:VALUES_SHOWN]
    )


def _sample_lines(columns: Sequence[Column], sample: QueryResult) -> list[str]:
    positions = [
        sample.columns.index(column.name)
        for column in columns
        if column.name in sample.columns
    ]
    header = " | ".join(sample.columns[position] for position in positions)
    rows = [
        " | ".join(_cell(row[position]) for position in positions)
        for row in sample.rows
    ]
    return [f"Sample rows ({len(sample.rows)}):", header, *rows]


def _cell(value: Any) -> str:
    if value is None:
        return "NULL"
    return shorten(str(value).replace("\n", " "), CELL_MAX_LENGTH)
