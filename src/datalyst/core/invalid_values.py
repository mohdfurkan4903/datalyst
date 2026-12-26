"""What is wrong with a value, in words for the person who entered it. Pydantic's own
are for programmers: "String should match pattern '^[a-z]+$'"."""

from collections.abc import Callable, Mapping
from typing import Any

Problem = Mapping[str, Any]  # one of ValidationError.errors()

_REASONS: dict[str, Callable[[dict[str, Any]], str]] = {
    "missing": lambda _: "is missing",
    "extra_forbidden": lambda _: "there is no such field",
    "string_too_long": lambda limits: f"at most {limits['max_length']:,} characters",
    "string_too_short": lambda limits: _least_characters(limits["min_length"]),
    "string_pattern_mismatch": lambda _: "this can't be used here",
    "greater_than": lambda limits: f"must be more than {limits['gt']}",
    "greater_than_equal": lambda limits: f"must be at least {limits['ge']}",
    "less_than": lambda limits: f"must be less than {limits['lt']}",
    "less_than_equal": lambda limits: f"must be at most {limits['le']}",
    "int_parsing": lambda _: "must be a whole number",
    "int_type": lambda _: "must be a whole number",
    "int_from_float": lambda _: "must be a whole number",
    "float_parsing": lambda _: "must be a number",
    "float_type": lambda _: "must be a number",
    "bool_parsing": lambda _: "must be true or false",
    "bool_type": lambda _: "must be true or false",
    "string_type": lambda _: "must be text",
    "list_type": lambda _: "must be a list",
    "dict_type": lambda _: "must be an object with fields",
    "model_type": lambda _: "must be an object with fields",
    "model_attributes_type": lambda _: "must be an object with fields",
    "literal_error": lambda limits: f"must be {limits['expected']}",
    "enum": lambda limits: f"must be {limits['expected']}",
}


def reason(problem: Problem) -> str:
    known = _REASONS.get(problem["type"])
    if known:
        return known(problem.get("ctx") or {})
    # Our own validators say it in words already.
    return str(problem["msg"]).removeprefix("Value error, ")


def _least_characters(least: int) -> str:
    return "enter something" if least == 1 else f"at least {least} characters"
