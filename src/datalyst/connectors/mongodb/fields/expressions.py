from collections.abc import Iterator
from typing import Any


def is_field_path(value: Any) -> bool:
    """ "$total" is a field; "$$NOW" is a variable and "$" is only a text."""
    return (
        isinstance(value, str)
        and len(value) > 1
        and value.startswith("$")
        and not value.startswith("$$")
    )


def paths_in_expression(expression: Any) -> Iterator[str]:
    if is_field_path(expression):
        yield expression.removeprefix("$")
    elif isinstance(expression, str):
        if expression.startswith(("$$ROOT.", "$$CURRENT.")):
            _, path = expression.split(".", 1)
            yield path
    elif isinstance(expression, list):
        for part in expression:
            yield from paths_in_expression(part)
    elif isinstance(expression, dict) and "$literal" not in expression:
        for part in expression.values():
            yield from paths_in_expression(part)


def filter_conditions(match_filter: Any) -> Iterator[tuple[str, Any]]:
    """Each field of a $match with its condition, also inside $and, $or and $nor.
    Operators such as $expr come out under their own name."""
    if not isinstance(match_filter, dict):
        return
    for name, condition in match_filter.items():
        if name in ("$and", "$or", "$nor") and isinstance(condition, list):
            for inner_filter in condition:
                yield from filter_conditions(inner_filter)
        else:
            yield name, condition
