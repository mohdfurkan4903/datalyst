"""What a column's sampled values show by themselves."""

import json
import math
from collections.abc import Sequence
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from datalyst.enrichment.short_text import shorten

EXAMPLES_KEPT = 5
EXAMPLE_MAX_LENGTH = 40
JSON_KEYS_KEPT = 15


def as_text(value: Any) -> str:
    if isinstance(value, datetime | date):
        return value.isoformat()
    if isinstance(value, Decimal):
        return format(value, "f")
    if isinstance(value, dict | list):
        return json.dumps(value, default=str)
    return str(value)


def pick_examples(texts: Sequence[str]) -> list[str]:
    distinct = dict.fromkeys(shorten(text, EXAMPLE_MAX_LENGTH) for text in texts)
    return list(distinct)[:EXAMPLES_KEPT]


def average_length(texts: Sequence[str]) -> float | None:
    if not texts:
        return None
    return round(sum(map(len, texts)) / len(texts), 1)


def lowest_and_highest(values: Sequence[Any]) -> tuple[str | None, str | None]:
    # NaN is neither less nor more than anything, and comparing it is an error.
    comparable = [value for value in values if not _is_nan(value)]
    if not comparable:
        return None, None
    try:
        return as_text(min(comparable)), as_text(max(comparable))
    except TypeError:
        return None, None


def _is_nan(value: Any) -> bool:
    return isinstance(value, float | Decimal) and math.isnan(value)


def json_keys(values: Sequence[Any]) -> list[str]:
    keys: dict[str, None] = {}
    for value in values:
        document = _read_json(value) if isinstance(value, str) else value
        if isinstance(document, dict):
            keys.update(dict.fromkeys(map(str, document)))
        if len(keys) >= JSON_KEYS_KEPT:
            break
    return list(keys)[:JSON_KEYS_KEPT]


def _read_json(text: str) -> Any:
    try:
        return json.loads(text)
    except ValueError:
        return None
