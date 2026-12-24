import logging
from dataclasses import dataclass, field

from datalyst.core.exceptions import QueryExecutionError
from datalyst.core.interfaces import CatalogIntrospector
from datalyst.core.models import (
    ColumnProfile,
    ColumnRef,
    Containment,
    DataSchema,
    InferredRelationship,
    SemanticType,
    Table,
    ValueCount,
)
from datalyst.enrichment.profiler import (
    VALUE_INDEX_MAX_DISTINCT,
    profile_table,
    wants_value_index,
)
from datalyst.enrichment.relationships import infer_relationships

logger = logging.getLogger(__name__)

PROMPT_VALUE_TYPES = frozenset(
    {
        SemanticType.CATEGORY,
        SemanticType.BOOLEAN_FLAG,
        SemanticType.COUNTRY_CODE,
        SemanticType.CURRENCY_CODE,
    }
)


@dataclass
class TableProfile:
    profiles: dict[str, ColumnProfile]
    values: dict[str, list[ValueCount]] = field(default_factory=dict)
    sample_values: dict[str, list[str]] = field(default_factory=dict)


def profile(
    introspector: CatalogIntrospector,
    table: Table,
    sample_rows: int = 500,
    value_scan_rows: int = 20_000,
) -> TableProfile:
    stats = introspector.column_stats(table.ref)
    sample = introspector.sample_rows(table.ref, sample_rows)
    first_pass = profile_table(table, stats, sample)
    values = _count_values(introspector, table, first_pass, value_scan_rows)
    profiles = profile_table(table, stats, sample, values)
    sample_values = {
        name: [top.value for top in column_profile.top_values]
        for name, column_profile in profiles.items()
        if column_profile.semantic_type in PROMPT_VALUE_TYPES
        and column_profile.top_values
    }
    return TableProfile(profiles=profiles, values=values, sample_values=sample_values)


def _count_values(
    introspector: CatalogIntrospector,
    table: Table,
    profiles: dict[str, ColumnProfile],
    scan_rows: int,
) -> dict[str, list[ValueCount]]:
    """The values of the columns that need a value index."""
    values = {}
    for column in table.columns:
        if not wants_value_index(column, profiles[column.name]):
            continue
        try:
            values[column.name] = introspector.top_values(
                ColumnRef(table=table.ref, column=column.name),
                limit=VALUE_INDEX_MAX_DISTINCT,
                scan_rows=scan_rows,
            )
        except QueryExecutionError as e:
            logger.warning(
                "Skipping values of %s.%s: %s", table.qualified_name, column.name, e
            )
    return values


def relationships(
    introspector: CatalogIntrospector, schema: DataSchema, sample_size: int = 1000
) -> list[InferredRelationship]:
    def contained(child: ColumnRef, parent: ColumnRef) -> Containment:
        try:
            return introspector.containment(child, parent, sample_size)
        except QueryExecutionError as e:
            logger.info(
                "Cannot compare %s with %s: %s",
                child.qualified_name,
                parent.qualified_name,
                e,
            )
            return Containment(sampled=0, matched=0)

    return infer_relationships(schema, contained)
