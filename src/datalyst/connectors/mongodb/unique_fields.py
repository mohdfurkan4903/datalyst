"""Finding fields whose values are unique, which is what makes links to a
collection findable."""

from collections.abc import Callable, Iterable
from typing import Any

from datalyst.core.models import Table


def uniquely_indexed_fields(indexes: Iterable[dict[str, Any]]) -> set[str]:
    """Fields that a unique index on that field alone covers in every document."""
    return {
        next(iter(index["key"]))
        for index in indexes
        if index.get("unique")
        and _is_on_one_plain_field(index)
        and not _leaves_documents_out(index)
    }


def _is_on_one_plain_field(index: dict[str, Any]) -> bool:
    """Plain: not hashed, text or geo, which have a text as their direction."""
    directions = list(dict(index.get("key") or {}).values())
    return len(directions) == 1 and isinstance(directions[0], int | float)


def _leaves_documents_out(index: dict[str, Any]) -> bool:
    return bool(index.get("sparse") or index.get("partialFilterExpression"))


def possible_keys(table: Table, is_key_type: Callable[[str], bool]) -> list[str]:
    """Fields worth counting to find out whether they are unique: those that
    could be keys, holding one value each (not inside a list)."""
    return [
        column.name
        for column in table.columns
        if column.name != "_id"
        and " in " not in column.data_type
        and not column.data_type.startswith("array")
        and is_key_type(column.data_type)
    ]


def count_values_pipeline(path: str) -> list[dict[str, Any]]:
    """Counts a field's different values exactly, and the documents without one.
    Missing and null values are grouped together, under null."""
    is_missing = {"$eq": ["$_id", None]}
    return [
        {"$group": {"_id": f"${path}", "n": {"$sum": 1}}},
        {
            "$group": {
                "_id": None,
                "values": {"$sum": {"$cond": [is_missing, 0, 1]}},
                "nulls": {"$sum": {"$cond": [is_missing, "$n", 0]}},
                "total": {"$sum": "$n"},
            }
        },
    ]
