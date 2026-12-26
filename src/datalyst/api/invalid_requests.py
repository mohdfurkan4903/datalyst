"""The message for a request that doesn't fit what a route takes."""

from collections.abc import Iterable

from datalyst.core.exceptions import brief
from datalyst.core.invalid_values import Problem, reason

NOT_JSON = "The request is not valid JSON."


def message(problems: Iterable[Problem]) -> str:
    return brief("; ".join(map(_one_message, problems)) or "Invalid request.")


def _one_message(problem: Problem) -> str:
    if problem["type"] == "json_invalid":
        return NOT_JSON
    field = ".".join(str(part) for part in problem.get("loc", ())[1:])
    if field == "email" and problem["type"] == "value_error":
        return "Enter a valid email address, such as ana@example.com."
    if field == "file" and problem["type"] == "value_error":
        return "Send a file with its name."
    return f"{field}: {reason(problem)}" if field else reason(problem)
