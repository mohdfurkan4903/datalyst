from collections.abc import Sequence
from typing import Any

from datalyst.core.models import (
    Column,
    ColumnProfile,
    ColumnStats,
    QueryResult,
    SemanticType,
    Table,
    ValueCount,
)
from datalyst.core.type_families import TypeFamily, type_family
from datalyst.enrichment.column_meaning import ColumnFacts, Meaning, find_meaning
from datalyst.enrichment.column_names import name_tokens
from datalyst.enrichment.sampled_values import (
    as_text,
    average_length,
    json_keys,
    lowest_and_highest,
    pick_examples,
)
from datalyst.enrichment.text_formats import dates_written_as

UNIQUE_MIN_RATIO = 0.99
CLEARLY_LOW_MAX_DISTINCT = 50
CLEARLY_LOW_MAX_RATIO = 0.1
TOP_VALUES_KEPT = 25
VALUE_INDEX_MAX_DISTINCT = 1000

# Text dates that sort in the order of time.
SORTABLE_DATE_FORMATS = ("YYYYMMDD", "YYYY-MM-DD")
TYPES_WITHOUT_VALUE_INDEX = frozenset(
    {
        SemanticType.EMAIL,
        SemanticType.URL,
        SemanticType.UUID,
        SemanticType.FREE_TEXT,
        SemanticType.PHONE,
        SemanticType.IDENTIFIER,
        SemanticType.MONEY,
        SemanticType.MONEY_CENTS,
    }
)


def profile_table(
    table: Table,
    stats: Sequence[ColumnStats],
    sample: QueryResult,
    top_values: dict[str, list[ValueCount]] | None = None,
) -> dict[str, ColumnProfile]:
    """``top_values`` are counted ones; without them, the statistics have to do."""
    counted_values = top_values or {}
    stats_by_column = {column_stats.column: column_stats for column_stats in stats}
    positions = {name: position for position, name in enumerate(sample.columns)}
    profiles = {}
    for column in table.columns:
        position = positions.get(column.name)
        sampled = [] if position is None else [row[position] for row in sample.rows]
        profiles[column.name] = _profile_column(
            column,
            sampled,
            stats_by_column.get(column.name) or ColumnStats(column=column.name),
            counted_values.get(column.name, []),
            is_key=table.primary_key == [column.name],
            row_count=table.row_estimate,
        )
    return profiles


def _profile_column(
    column: Column,
    sampled: list[Any],
    stats: ColumnStats,
    counted_values: list[ValueCount],
    *,
    is_key: bool,
    row_count: int | None,
) -> ColumnProfile:
    present = [value for value in sampled if value is not None]
    texts = [as_text(value) for value in present]
    family = type_family(column.data_type)
    sampled_whole_table = row_count is not None and len(sampled) >= row_count
    distinct_count = _distinct_count(stats, texts, sampled_whole_table)
    unique = is_key or _is_unique(distinct_count, row_count)
    meaning = find_meaning(
        ColumnFacts(
            name_tokens=frozenset(name_tokens(column.name)),
            family=family,
            texts=texts,
            distinct_count=distinct_count,
            unique=unique,
            row_count=row_count,
        )
    )
    min_value, max_value = _value_range(family, meaning, stats, present)
    top_values = counted_values or _estimated_top_values(stats, row_count)
    return ColumnProfile(
        sampled_rows=len(sampled),
        null_fraction=_null_fraction(stats, sampled),
        distinct_count=distinct_count,
        unique=unique,
        min_value=min_value,
        max_value=max_value,
        average_length=average_length(texts) if family == "text" else None,
        examples=pick_examples(texts),
        top_values=top_values[:TOP_VALUES_KEPT],
        semantic_type=meaning.semantic_type,
        format=meaning.format,
        json_keys=json_keys(present) if family == "json" else [],
    )


def _null_fraction(stats: ColumnStats, sampled: list[Any]) -> float | None:
    if stats.null_fraction is not None:
        return stats.null_fraction
    if not sampled:
        return None
    present_count = sum(value is not None for value in sampled)
    return round(1 - present_count / len(sampled), 4)


def _distinct_count(
    stats: ColumnStats, texts: list[str], sampled_whole_table: bool
) -> float | None:
    if stats.distinct is not None:
        return stats.distinct
    if not texts:
        return None
    seen = len(set(texts))
    is_clearly_low = (
        seen <= CLEARLY_LOW_MAX_DISTINCT and seen / len(texts) <= CLEARLY_LOW_MAX_RATIO
    )
    return float(seen) if sampled_whole_table or is_clearly_low else None


def _is_unique(distinct_count: float | None, row_count: int | None) -> bool:
    if distinct_count is None or row_count is None or row_count <= 1:
        return False
    return distinct_count >= row_count * UNIQUE_MIN_RATIO


def _estimated_top_values(
    stats: ColumnStats, row_count: int | None
) -> list[ValueCount]:
    if not row_count:
        return []
    shares = zip(stats.common_values, stats.common_frequencies, strict=False)
    return [
        ValueCount(value=value, count=max(1, round(share * row_count)))
        for value, share in shares
    ]


def _value_range(
    family: TypeFamily, meaning: Meaning, stats: ColumnStats, present: list[Any]
) -> tuple[str | None, str | None]:
    bounds = stats.histogram_bounds
    if meaning.format in SORTABLE_DATE_FORMATS:
        bounds = dates_written_as(meaning.format, bounds)
        present = dates_written_as(meaning.format, [as_text(v) for v in present])
    elif family not in ("integer", "decimal", "temporal"):
        return None, None
    if meaning.semantic_type == SemanticType.IDENTIFIER:
        return None, None
    if len(bounds) >= 2:
        return bounds[0], bounds[-1]
    return lowest_and_highest(present)


def wants_value_index(column: Column, profile: ColumnProfile) -> bool:
    """Whether people are likely to name this column's values in a question."""
    if type_family(column.data_type) not in ("text", "integer"):
        return False
    if profile.semantic_type in TYPES_WITHOUT_VALUE_INDEX:
        return False
    if profile.unique and profile.semantic_type != SemanticType.CATEGORY:
        return False
    if profile.distinct_count is None:
        return False
    return 0 < profile.distinct_count <= VALUE_INDEX_MAX_DISTINCT
