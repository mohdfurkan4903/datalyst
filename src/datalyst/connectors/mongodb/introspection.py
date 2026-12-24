"""Datalyst's description of a collection: from the fields of some of its
documents, and from its validation rules when it has them."""

import hashlib
import json
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any

from datalyst.connectors.mongodb.shape import MAX_LEVELS, Shape
from datalyst.core.models import Column, Table, TableFingerprint, TableKind, TableRef

MAX_FIELDS = 300
# How common a field must be for its coming or going to count as a change.
# Rarer ones come and go as documents do.
FINGERPRINT_SHARE = 0.2

Rules = dict[str, Any]  # written as $jsonSchema


@dataclass(frozen=True)
class Collection:
    """What listCollections says about one."""

    database: str
    name: str
    kind: str = "collection"  # or view, timeseries
    rules: Rules = field(default_factory=dict)

    @property
    def ref(self) -> TableRef:
        return TableRef(schema_name=self.database, name=self.name)

    @property
    def table_kind(self) -> TableKind:
        return TableKind.VIEW if self.kind == "view" else TableKind.TABLE


def build_table(collection: Collection, shape: Shape, count: int | None) -> Table:
    return Table(
        schema_name=collection.database,
        name=collection.name,
        kind=collection.table_kind,
        row_estimate=count,
        description=_description(collection.rules),
        primary_key=["_id"] if collection.kind == "collection" else [],
        columns=_columns(shape, dict(_rules_by_path(collection.rules))),
    )


def _columns(shape: Shape, rules_by_path: dict[str, Rules]) -> list[Column]:
    """The fields that documents have, then those only the rules know."""
    types = shape.types()
    for path, rules in rules_by_path.items():
        declared_type = rules.get("bsonType") or rules.get("type")
        if path not in types and isinstance(declared_type, str):
            types[path] = declared_type
    return [
        Column(
            name=path,
            data_type=data_type,
            nullable=not _is_in_every_document(shape, path),
            description=_description(rules_by_path.get(path, {})),
        )
        for path, data_type in list(types.items())[:MAX_FIELDS]
    ]


def _rules_by_path(rules: Rules, prefix: str = "") -> Iterator[tuple[str, Rules]]:
    properties = rules.get("properties")
    if not isinstance(properties, dict) or prefix.count(".") >= MAX_LEVELS:
        return
    for name, field_rules in properties.items():
        if isinstance(field_rules, dict):
            path = f"{prefix}{name}"
            yield path, field_rules
            yield from _rules_by_path(field_rules, f"{path}.")


def _is_in_every_document(shape: Shape, path: str) -> bool:
    return path in shape.fields and shape.fields[path].documents >= shape.documents


def _description(rules: Rules) -> str | None:
    description = rules.get("description")
    return description if isinstance(description, str) else None


# WARNING: fingerprints are saved. Any change to these facts makes every
# collection look altered at the next sync.
def fingerprint(
    collection: Collection, shape: Shape, count: int | None
) -> TableFingerprint:
    """Changes with the common fields and the declared rules, and each time the
    collection doubles, so that rarer new fields are noticed too."""
    common_from = shape.documents * FINGERPRINT_SHARE
    common_fields = {
        path: sorted(found.type_counts)
        for path, found in shape.fields.items()
        if found.documents >= common_from
    }
    times_doubled = (count or 0).bit_length()
    facts = [
        collection.kind,
        json.dumps(collection.rules, sort_keys=True, default=str),
        json.dumps(common_fields, sort_keys=True),
        times_doubled,
    ]
    return TableFingerprint(
        table=collection.ref,
        kind=collection.table_kind,
        fingerprint=hashlib.md5(repr(facts).encode()).hexdigest(),
        row_estimate=count,
    )
