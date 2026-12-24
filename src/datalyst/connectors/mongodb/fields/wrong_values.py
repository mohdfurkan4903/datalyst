import re
from typing import Any

from datalyst.connectors.mongodb.fields.available import Fields, value_type
from datalyst.connectors.mongodb.fields.comparisons import comparisons
from datalyst.connectors.mongodb.fields.names_made import names_made
from datalyst.connectors.mongodb.fields.stages import replaces_the_document
from datalyst.connectors.mongodb.query import MongoQuery

NUMBER_TYPES = frozenset({"int", "long", "double", "decimal"})
ISO_DATE = re.compile(r"\d{4}-\d{2}(-\d{2}.*)?$")
OBJECT_ID = re.compile(r"[0-9a-fA-F]{24}$")


def wrong_values(query: MongoQuery, fields: Fields) -> list[str]:
    """Comparisons that can never match, because the field holds another type."""
    made_by_query = names_made(query.pipeline)
    if replaces_the_document(query.pipeline):
        return []
    problems = []
    for path, compared_with in comparisons(query.pipeline):
        if path.split(".")[0] in made_by_query:
            continue
        held_type = value_type(fields.get(path, ""))
        values = compared_with if isinstance(compared_with, list) else [compared_with]
        problems += [_problem_with_value(path, held_type, value) for value in values]
    return list(dict.fromkeys(problem for problem in problems if problem))


def _problem_with_value(path: str, held_type: str, value: Any) -> str | None:
    if isinstance(value, str):
        is_expression = value.startswith("$")
        return None if is_expression else _problem_with_text(path, held_type, value)
    if isinstance(value, int | float) and not isinstance(value, bool):
        return _problem_with_number(path, held_type)
    return None


def _problem_with_text(path: str, held_type: str, text: str) -> str | None:
    if held_type == "date":
        example = text if ISO_DATE.match(text) else "2025-01-31"
        return (
            f'Field "{path}" holds dates: compare it with ISODate("{example}"), '
            "not with a text."
        )
    if held_type == "objectId":
        example = text if OBJECT_ID.match(text) else "..."
        return f'Field "{path}" holds ids: compare it with ObjectId("{example}").'
    if held_type in NUMBER_TYPES:
        return f'Field "{path}" holds numbers: compare it with a number, not a text.'
    return None


def _problem_with_number(path: str, held_type: str) -> str | None:
    if held_type == "string":
        return f'Field "{path}" holds texts: compare it with a text, in quotes.'
    if held_type == "date":
        return f'Field "{path}" holds dates: compare it with ISODate("...").'
    return None
