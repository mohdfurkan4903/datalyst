from collections import Counter
from datetime import datetime
from typing import Any
from uuid import UUID

from bson import Binary, Decimal128, Int64, ObjectId, Regex, Timestamp
from bson.datetime_ms import DatetimeMS

INT32_LIMIT = 2**31
UUID_SUBTYPES = (3, 4)
NUMBER_TYPES = ("int", "long", "double", "decimal")  # the narrowest first
TYPE_NAMES = (
    (bool, "bool"),
    (Int64, "long"),
    (float, "double"),
    (str, "string"),
    (datetime, "date"),
    (DatetimeMS, "date"),
    (ObjectId, "objectId"),
    (Decimal128, "decimal"),
    (dict, "object"),
    (list, "array"),
    (Timestamp, "timestamp"),
    (UUID, "uuid"),
    (Regex, "regex"),
    (bytes, "binData"),
)


def bson_type(value: Any) -> str:
    """The type's name as MongoDB writes it."""
    if isinstance(value, Binary) and value.subtype in UUID_SUBTYPES:
        return "uuid"
    for python_type, name in TYPE_NAMES:
        if isinstance(value, python_type):
            return name
    if isinstance(value, int):
        return "int" if -INT32_LIMIT <= value < INT32_LIMIT else "long"
    return type(value).__name__.lower()


def types_held(value: Any) -> set[str]:
    """One type, or for a list one for each kind of value in it."""
    if not isinstance(value, list):
        return {bson_type(value)}
    item_types = {bson_type(item) for item in value if item is not None}
    return {f"array<{item_type}>" for item_type in item_types} or {"array"}


def combined_type(type_counts: Counter[str]) -> str:
    """One text for all the types a field has, such as "string | int"."""
    types = _commonest_first(type_counts)
    if len(types) > 1 and "array" in types:
        types.remove("array")  # an empty list says nothing about its values
    return " | ".join(_with_one_number_type(types)) or "null"


def _commonest_first(type_counts: Counter[str]) -> list[str]:
    # A tie must not depend on which document came first, or the type would
    # change from one look to the next.
    return sorted(
        type_counts, key=lambda name: (-type_counts[name], name in NUMBER_TYPES, name)
    )


def _with_one_number_type(types: list[str]) -> list[str]:
    """Whole numbers are stored as int in a double field: only the widest number
    type is kept."""
    numbers = [name for name in types if name in NUMBER_TYPES]
    if len(numbers) < 2:
        return types
    widest = max(numbers, key=NUMBER_TYPES.index)
    return list(
        dict.fromkeys(widest if name in NUMBER_TYPES else name for name in types)
    )
