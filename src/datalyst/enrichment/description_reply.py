"""Reads the model's reply, which may be wrapped in other text, incomplete or wrong."""

import json
import re
from collections.abc import Sequence
from typing import Any

from pydantic import ValidationError

from datalyst.core.models import ColumnDescription, TableDescription
from datalyst.enrichment.short_text import shorten

DESCRIPTION_MAX_LENGTH = 400
SYNONYMS_KEPT = 8
SYNONYM_MAX_LENGTH = 40
QUESTIONS_KEPT = 3
QUESTION_MAX_LENGTH = 200

_JSON_OBJECT = re.compile(r"\{.*\}", re.DOTALL)


def parse_description(text: str, columns: Sequence[str]) -> TableDescription:
    """Raises ValueError, with a reason the model can act on, if it is unusable."""
    reply = _read_json_object(text)
    known_columns = _known_columns(reply.get("columns"), columns)
    try:
        description = TableDescription.model_validate(
            {**reply, "columns": known_columns}
        )
    except ValidationError as e:
        raise ValueError(f"unexpected shape ({e.error_count()} problems)") from e
    if not description.description.strip():
        raise ValueError("the table description is empty")
    return _tidy(description)


def _read_json_object(text: str) -> dict[str, Any]:
    match = _JSON_OBJECT.search(text)
    if match is None:
        raise ValueError("no JSON object found")
    try:
        return json.loads(match.group(0))
    except json.JSONDecodeError as e:
        raise ValueError(f"invalid JSON ({e})") from e


def _known_columns(described: Any, columns: Sequence[str]) -> dict[str, Any]:
    """Drops invented columns and empty descriptions, and corrects upper and lower
    case in names."""
    if not isinstance(described, dict):
        return {}
    real_names = {name.lower(): name for name in columns}
    known = {}
    for name, description in described.items():
        real_name = real_names.get(name.lower())
        if isinstance(description, str):
            description = {"description": description}
        if real_name is not None and _says_something(description):
            known[real_name] = description
    return known


def _says_something(description: Any) -> bool:
    if not isinstance(description, dict):
        return False
    return bool(str(description.get("description", "")).strip())


def _tidy(description: TableDescription) -> TableDescription:
    return TableDescription(
        description=_tidy_text(description.description),
        synonyms=_tidy_synonyms(description.synonyms),
        example_questions=_distinct_short_texts(
            description.example_questions, QUESTION_MAX_LENGTH
        )[:QUESTIONS_KEPT],
        columns={
            name: ColumnDescription(
                description=_tidy_text(column.description),
                synonyms=_tidy_synonyms(column.synonyms),
            )
            for name, column in description.columns.items()
        },
    )


def _tidy_text(text: str) -> str:
    return shorten(_on_one_line(text), DESCRIPTION_MAX_LENGTH)


def _tidy_synonyms(synonyms: list[str]) -> list[str]:
    return _distinct_short_texts(synonyms, SYNONYM_MAX_LENGTH)[:SYNONYMS_KEPT]


def _distinct_short_texts(texts: list[str], max_length: int) -> list[str]:
    """Without duplicates, and without those that are empty or too long."""
    distinct = dict.fromkeys(_on_one_line(text) for text in texts)
    return [text for text in distinct if 0 < len(text) <= max_length]


def _on_one_line(text: str) -> str:
    return " ".join(text.split())
