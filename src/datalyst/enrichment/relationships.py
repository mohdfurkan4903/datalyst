"""Links between tables that nobody declared: names suggest them, values prove them."""

import re
from collections.abc import Callable
from dataclasses import dataclass

from datalyst.core.models import (
    Column,
    ColumnRef,
    Containment,
    DataSchema,
    InferredRelationship,
    Table,
    TableKind,
)
from datalyst.core.type_families import TypeFamily, type_family
from datalyst.enrichment.link_names import name_score

MIN_NAME_SCORE = 0.5
MIN_CONTAINMENT = 0.98
MOSTLY_NULL = 0.5
KEY_FAMILIES = frozenset({"integer", "text", "uuid"})
NOISE_TABLE = re.compile(
    r"(^|_)(tmp|temp|bkp|backup|bak|old|copy|stg|staging|archive|arch|test)(_|$|\d)"
)

ContainmentCheck = Callable[[ColumnRef, ColumnRef], Containment]


@dataclass(frozen=True)
class Candidate:
    child: ColumnRef
    parent: ColumnRef
    name_score: float
    reason: str


@dataclass(frozen=True)
class KeyColumn:
    """A column whose type could hold keys."""

    table: Table
    column: Column
    family: TypeFamily

    @property
    def ref(self) -> ColumnRef:
        return ColumnRef(table=self.table.ref, column=self.column.name)

    @property
    def is_primary_key(self) -> bool:
        return self.table.primary_key == [self.column.name]


def infer_relationships(
    schema: DataSchema, containment: ContainmentCheck
) -> list[InferredRelationship]:
    """At most one link for each child column: the one that is most certain."""
    by_child: dict[ColumnRef, list[Candidate]] = {}
    for candidate in candidates(schema):
        by_child.setdefault(candidate.child, []).append(candidate)

    accepted = []
    for options in by_child.values():
        best_names_first = sorted(options, key=lambda option: -option.name_score)
        checked = [_check_values(option, containment) for option in best_names_first]
        proven = [relationship for relationship in checked if relationship]
        if proven:
            accepted.append(max(proven, key=lambda found: found.confidence))
    return sorted(
        accepted,
        key=lambda found: (found.child.qualified_name, found.parent.qualified_name),
    )


def _check_values(
    candidate: Candidate, containment: ContainmentCheck
) -> InferredRelationship | None:
    result = containment(candidate.child, candidate.parent)
    if result.sampled == 0 or result.ratio < MIN_CONTAINMENT:
        return None
    return InferredRelationship(
        child=candidate.child,
        parent=candidate.parent,
        confidence=round((0.5 + 0.5 * candidate.name_score) * result.ratio, 3),
        evidence={
            "name_score": candidate.name_score,
            "reason": candidate.reason,
            "sampled": result.sampled,
            "matched": result.matched,
        },
    )


def candidates(schema: DataSchema) -> list[Candidate]:
    """The pairs of columns whose names and types suggest a link."""
    tables = [
        table
        for table in schema.tables
        if table.kind == TableKind.TABLE and not is_noise_table(table)
    ]
    key_columns = [
        KeyColumn(table, column, family)
        for table in tables
        for column in table.columns
        if (family := type_family(column.data_type)) in KEY_FAMILIES
    ]
    children = [key for key in key_columns if not _has_declared_link(key)]
    parents = [key for key in key_columns if _can_be_parent(key)]
    pairs = (_compare(child, parent) for child in children for parent in parents)
    return [candidate for candidate in pairs if candidate]


def is_noise_table(table: Table) -> bool:
    return bool(NOISE_TABLE.search(table.name.lower()))


def _has_declared_link(child: KeyColumn) -> bool:
    return any(link.column == child.column.name for link in child.table.foreign_keys)


def _can_be_parent(key: KeyColumn) -> bool:
    if key.is_primary_key:
        return True
    profile = key.column.profile
    if profile is None or not profile.unique:
        return False
    return (profile.null_fraction or 0) <= MOSTLY_NULL


def _compare(child: KeyColumn, parent: KeyColumn) -> Candidate | None:
    if child.family != parent.family:
        return None
    if child.is_primary_key and not parent.is_primary_key:
        return None  # the link goes the other way
    match = name_score(child.table, child.column, parent.table, parent.column)
    if match.score < MIN_NAME_SCORE:
        return None
    return Candidate(child.ref, parent.ref, match.score, match.reason)
