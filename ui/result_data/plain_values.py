import json
from typing import Any

# How the server sends the numbers JSON doesn't have.
NOT_FINITE = ("NaN", "Infinity", "-Infinity")


def drawable(rows: list[list[Any]]) -> list[list[Any]]:
    """Rows a table and a chart can take: lists and objects, and whole numbers
    past 64 bits, as text."""
    return [[_drawable(value) for value in row] for row in rows]


def _drawable(value: Any) -> Any:
    if isinstance(value, list | dict):
        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, int) and not -(2**63) <= value < 2**63:
        return str(value)
    return value
