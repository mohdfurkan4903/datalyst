from collections.abc import Iterator
from typing import Any

from datalyst.connectors.mongodb.fields.expressions import (
    filter_conditions,
    is_field_path,
)
from datalyst.connectors.mongodb.fields.stages import every_stage

COMPARISONS = frozenset({"$eq", "$ne", "$gt", "$gte", "$lt", "$lte", "$in", "$nin"})

# A field's path and the value (or list of values) it is compared with.
Comparison = tuple[str, Any]


def comparisons(pipeline: Any) -> Iterator[Comparison]:
    for stage, options in every_stage(pipeline):
        if stage == "$match":
            yield from _comparisons_in_filter(options)
        yield from _comparisons_in_expression(options)


def _comparisons_in_filter(match_filter: Any) -> Iterator[Comparison]:
    """Those written as {total: 5} or {total: {$gt: 5}}."""
    for name, condition in filter_conditions(match_filter):
        if not name.startswith("$"):
            for value in _compared_values(condition):
                yield name, value


def _compared_values(condition: Any) -> list[Any]:
    if isinstance(condition, dict):
        condition = condition.get("$not", condition)
    if not isinstance(condition, dict):
        return [condition]
    return [value for operator, value in condition.items() if operator in COMPARISONS]


def _comparisons_in_expression(expression: Any) -> Iterator[Comparison]:
    """Those written as {$gt: ["$total", 5]}."""
    if isinstance(expression, list):
        for part in expression:
            yield from _comparisons_in_expression(part)
    elif isinstance(expression, dict):
        for operator, operands in expression.items():
            if operator in COMPARISONS:
                yield from _fields_compared(operands)
            yield from _comparisons_in_expression(operands)


def _fields_compared(operands: Any) -> Iterator[Comparison]:
    if not isinstance(operands, list) or len(operands) != 2:
        return
    left, right = operands
    if is_field_path(left):
        yield left.removeprefix("$"), right
    if is_field_path(right):
        yield right.removeprefix("$"), left
