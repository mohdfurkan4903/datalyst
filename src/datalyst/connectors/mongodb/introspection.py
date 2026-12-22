"""Working out what a collection holds. MongoDB declares no columns, so fields
are read from the oldest and the newest documents, and from the collection's
validation rules when it has them.

A field inside an object is a column with dots in its name (``address.city``).
One inside a list says so in its type: ``items.sku`` is ``string in items[]``.
"""

import hashlib
import json
from collections import Counter
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any
from uuid import UUID

from bson import Binary, Decimal128, Int64, ObjectId, Regex, Timestamp

from datalyst.core.models import Column, Table, TableFingerprint, TableKind, TableRef

MAX_LEVELS = 6
MAX_FIELDS = 300
# An object with more different keys than this, most of them rare, is a lookup
# table keyed by value ({"2025-01-01": 3, ...}), not a set of fields.
MAX_KEYS = 40
RARE_KEY = 0.2
INT32 = 2**31
# How common a field must be for its coming or going to count as a change.
# Rarer ones come and go as documents do.
FINGERPRINT_SHARE = 0.2

_NUMBERS = ("int", "long", "double", "decimal")


@dataclass
class _Field:
    types: Counter[str] = field(default_factory=Counter)
    seen: int = 0  # documents with a value here
    inside: str | None = None  # the innermost list it is in


@dataclass
class Shape:
    """The fields of some documents, by path."""

    documents: int = 0
    fields: dict[str, _Field] = field(default_factory=dict)

    @classmethod
    def of(cls, documents: Iterable[dict[str, Any]]) -> "Shape":
        shape = cls()
        for document in documents:
            shape.documents += 1
            seen: set[str] = set()
            shape._add(document, "", None, 0, seen)
            for path in seen:
                shape.fields[path].seen += 1
        shape._drop_varying_keys()
        return shape

    def _add(
        self,
        value: dict[str, Any],
        prefix: str,
        inside: str | None,
        level: int,
        seen: set[str],
    ) -> None:
        for key, inner in value.items():
            if not key or "." in key or key.startswith("$"):
                continue  # can't be named in a query
            path = f"{prefix}{key}"
            found = self.fields.setdefault(path, _Field(inside=inside))
            if inner is None:
                continue
            seen.add(path)
            deeper = level + 1 < MAX_LEVELS
            if isinstance(inner, dict):
                found.types["object"] += 1
                if deeper:
                    self._add(inner, f"{path}.", inside, level + 1, seen)
            elif isinstance(inner, list):
                kinds = {bson_type(one) for one in inner if one is not None}
                for kind in kinds:
                    found.types[f"array<{kind}>"] += 1
                if not kinds:
                    found.types["array"] += 1
                for one in inner:
                    if isinstance(one, dict) and deeper:
                        self._add(one, f"{path}.", path, level + 1, seen)
            else:
                found.types[bson_type(inner)] += 1

    def _drop_varying_keys(self) -> None:
        children: dict[str, list[str]] = {}
        for path in self.fields:
            if "." in path:
                children.setdefault(path.rsplit(".", 1)[0], []).append(path)
        for parent, paths in children.items():
            whole = max(1, self.fields[parent].seen if parent in self.fields else 0)
            rare = sum(1 for path in paths if self.fields[path].seen < whole * RARE_KEY)
            if len(paths) > MAX_KEYS and rare > len(paths) / 2:
                for path in [p for p in self.fields if p.startswith(f"{parent}.")]:
                    del self.fields[path]

    def types(self) -> dict[str, str]:
        return {path: _type(found) for path, found in self.fields.items()}


def bson_type(value: Any) -> str:
    if isinstance(value, bool):
        return "bool"
    if isinstance(value, Int64):
        return "long"
    if isinstance(value, int):
        return "int" if -INT32 <= value < INT32 else "long"
    for kind, name in (
        (float, "double"),
        (str, "string"),
        (datetime, "date"),
        (ObjectId, "objectId"),
        (Decimal128, "decimal"),
        (dict, "object"),
        (list, "array"),
        (Timestamp, "timestamp"),
        (UUID, "uuid"),
        (Regex, "regex"),
    ):
        if isinstance(value, kind):
            return name
    if isinstance(value, Binary):
        return "uuid" if value.subtype in (3, 4) else "binData"
    return "binData" if isinstance(value, bytes) else type(value).__name__.lower()


def _type(found: _Field) -> str:
    # The commonest first. A tie must not depend on which document came first, or
    # the type would change from one look to the next.
    kinds = sorted(
        found.types, key=lambda kind: (-found.types[kind], kind in _NUMBERS, kind)
    )
    if len(kinds) > 1 and "array" in kinds:
        kinds.remove("array")  # an empty list says nothing about its values
    numbers = [kind for kind in kinds if kind in _NUMBERS]
    if len(numbers) > 1:  # whole numbers are stored as int in a double field
        widest = max(numbers, key=_NUMBERS.index)
        kinds = list(
            dict.fromkeys(widest if kind in _NUMBERS else kind for kind in kinds)
        )
    name = " | ".join(kinds) or "null"
    return f"{name} in {found.inside}[]" if found.inside else name


@dataclass(frozen=True)
class Collection:
    """What listCollections says about one."""

    database: str
    name: str
    kind: str = "collection"  # or view, timeseries
    rules: dict[str, Any] = field(default_factory=dict)  # its $jsonSchema

    @property
    def ref(self) -> TableRef:
        return TableRef(schema_name=self.database, name=self.name)

    @property
    def table_kind(self) -> TableKind:
        return TableKind.VIEW if self.kind == "view" else TableKind.TABLE


def _described(rules: dict[str, Any], prefix: str = "") -> Iterator[tuple[str, dict]]:
    properties = rules.get("properties")
    for name, rule in properties.items() if isinstance(properties, dict) else []:
        if isinstance(rule, dict) and prefix.count(".") < MAX_LEVELS:
            yield f"{prefix}{name}", rule
            yield from _described(rule, f"{prefix}{name}.")


def build_table(collection: Collection, shape: Shape, count: int | None) -> Table:
    declared = dict(_described(collection.rules))
    types = shape.types()
    for path, rule in declared.items():
        kind = rule.get("bsonType") or rule.get("type")
        if path not in types and isinstance(kind, str):
            types[path] = kind
    columns = []
    for path, data_type in list(types.items())[:MAX_FIELDS]:
        found = shape.fields.get(path)
        about = declared.get(path, {}).get("description")
        columns.append(
            Column(
                name=path,
                data_type=data_type,
                nullable=found is None or found.seen < shape.documents,
                description=about if isinstance(about, str) else None,
            )
        )
    about = collection.rules.get("description")
    return Table(
        schema_name=collection.database,
        name=collection.name,
        kind=collection.table_kind,
        row_estimate=count,
        description=about if isinstance(about, str) else None,
        primary_key=["_id"] if collection.kind == "collection" else [],
        columns=columns,
    )


def fingerprint(
    collection: Collection, shape: Shape, count: int | None
) -> TableFingerprint:
    """Changes with the common fields and the declared rules, and each time the
    collection doubles, so that rarer new fields are noticed too."""
    common = {
        path: sorted(found.types)
        for path, found in shape.fields.items()
        if found.seen >= shape.documents * FINGERPRINT_SHARE
    }
    facts = [
        collection.kind,
        json.dumps(collection.rules, sort_keys=True, default=str),
        json.dumps(common, sort_keys=True),
        (count or 0).bit_length(),
    ]
    return TableFingerprint(
        table=collection.ref,
        kind=collection.table_kind,
        fingerprint=hashlib.md5(repr(facts).encode()).hexdigest(),
        row_estimate=count,
    )


def unique_fields(indexes: Iterable[dict[str, Any]]) -> set[str]:
    """Fields that a unique index on that field alone covers in every document.
    A sparse or partial one leaves some documents out, so it says less."""
    found = set()
    for index in indexes:
        keys = list(dict(index.get("key") or {}).items())
        if (
            index.get("unique")
            and len(keys) == 1
            and isinstance(keys[0][1], int | float)  # not hashed, text or geo
            and not index.get("sparse")
            and not index.get("partialFilterExpression")
        ):
            found.add(keys[0][0])
    return found


def countable(table: Table, key_family: Callable[[str], bool]) -> list[str]:
    """Fields worth counting to find out whether they are unique: those that
    could be keys, holding one value each (not inside a list)."""
    return [
        column.name
        for column in table.columns
        if column.name != "_id"
        and " in " not in column.data_type
        and not column.data_type.startswith("array")
        and key_family(column.data_type)
    ]


def distinct_pipeline(path: str) -> list[dict[str, Any]]:
    """Counts a field's different values exactly, and the documents without one.
    Missing and null values are grouped together, under null."""
    missing = {"$eq": ["$_id", None]}
    return [
        {"$group": {"_id": f"${path}", "n": {"$sum": 1}}},
        {
            "$group": {
                "_id": None,
                "values": {"$sum": {"$cond": [missing, 0, 1]}},
                "nulls": {"$sum": {"$cond": [missing, "$n", 0]}},
                "total": {"$sum": "$n"},
            }
        },
    ]


def at_path(value: Any, path: str) -> Any:
    """The value at a dotted path; inside a list, its first one."""
    for part in path.split("."):
        while isinstance(value, list):
            value = next((v for v in value if isinstance(v, dict) and part in v), None)
        if not isinstance(value, dict):
            return None
        value = value.get(part)
    return value
