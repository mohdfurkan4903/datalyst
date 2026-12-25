"""The fields of a collection, learned from some of its documents, as MongoDB
declares no columns.

A field inside an object has dots in its name (``address.city``). One inside a
list says so in its type: ``items.sku`` is ``string in items[]``.
"""

from collections import Counter, defaultdict
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from typing import Any, NamedTuple

from datalyst.connectors.mongodb.field_types import combined_type, types_held

MAX_LEVELS = 6
# An object with more different keys than this, most of them rare, is a lookup
# table keyed by value ({"2025-01-01": 3, ...}), not a set of fields.
MAX_KEYS = 40
RARE_KEY_SHARE = 0.2


@dataclass
class Field:
    innermost_list: str | None  # the path of the closest list it is in
    type_counts: Counter[str] = field(default_factory=Counter)
    documents: int = 0  # how many have a value here

    @property
    def type(self) -> str:
        name = combined_type(self.type_counts)
        return f"{name} in {self.innermost_list}[]" if self.innermost_list else name


Fields = dict[str, Field]  # by path


@dataclass
class Shape:
    documents: int = 0
    fields: Fields = field(default_factory=dict)

    @classmethod
    def of(cls, documents: Iterable[dict[str, Any]]) -> "Shape":
        shape = cls()
        for document in documents:
            shape.documents += 1
            _count_document(shape.fields, document)
        _drop_keys_that_are_values(shape.fields)
        return shape

    def types(self) -> dict[str, str]:
        return {path: found.type for path, found in self.fields.items()}


class FoundValue(NamedTuple):
    path: str
    value: Any
    innermost_list: str | None


def _count_document(fields: Fields, document: dict[str, Any]) -> None:
    paths_with_value = set()
    for path, value, innermost_list in _values_in(document):
        found = fields.setdefault(path, Field(innermost_list))
        if value is not None:
            found.type_counts.update(types_held(value))
            paths_with_value.add(path)
    for path in paths_with_value:  # once, however many list items have it
        fields[path].documents += 1


def _values_in(
    members: dict[str, Any],
    prefix: str = "",
    innermost_list: str | None = None,
    level: int = 1,
) -> Iterator[FoundValue]:
    """Every value that a query can name, objects and lists included."""
    for name, value in members.items():
        if not name or "." in name or name.startswith("$"):
            continue  # can't be named in a query
        path = f"{prefix}{name}"
        yield FoundValue(path, value, innermost_list)
        if level == MAX_LEVELS:
            continue
        if isinstance(value, dict):
            yield from _values_in(value, f"{path}.", innermost_list, level + 1)
        elif isinstance(value, list):
            for item in value:
                if isinstance(item, dict):
                    yield from _values_in(item, f"{path}.", path, level + 1)


def _drop_keys_that_are_values(fields: Fields) -> None:
    paths_by_parent = defaultdict(list)
    for path in fields:
        parent, dot, _ = path.rpartition(".")
        if dot:
            paths_by_parent[parent].append(path)
    # Outer objects come first, and take the objects inside them along.
    for parent, paths in paths_by_parent.items():
        if parent in fields and _is_lookup_table(fields, parent, paths):
            for path in [path for path in fields if path.startswith(f"{parent}.")]:
                del fields[path]


def _is_lookup_table(fields: Fields, parent: str, paths: list[str]) -> bool:
    documents = fields[parent].documents if parent in fields else 0
    rare_below = max(1, documents) * RARE_KEY_SHARE
    rare = [path for path in paths if fields[path].documents < rare_below]
    return len(paths) > MAX_KEYS and len(rare) > len(paths) / 2
