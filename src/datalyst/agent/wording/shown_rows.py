"""What the model gets to read about an answer."""

import json
import math
import re
from typing import Any

from datalyst.agent.prompts.text import about_source, one_line
from datalyst.core.models import DataSchema, QueryResult

MOST_ROWS = 30
MOST_COLUMNS = 15
MOST_CHARACTERS = 6000
LONGEST_VALUE = 100
MOST_NOTES = 20


def show_rows(result: QueryResult) -> str:
    """The first rows, one in a line, as far as they fit."""
    rows = result.model_dump(mode="json")["rows"]
    lines = [_line(result.columns)]
    left = MOST_CHARACTERS - len(lines[0])
    for row in rows[:MOST_ROWS]:
        line = _line(row)
        left -= len(line)
        if left < 0:
            break
        lines.append(line)
    number = len(lines) - 1
    title = f"Rows (the first {number}):" if number < len(rows) else "Rows:"
    return "\n".join([title, *lines])


def _line(row: list[Any]) -> str:
    return json.dumps([_short(value) for value in row[:MOST_COLUMNS]], default=str)


def _short(value: Any) -> Any:
    if isinstance(value, float) and math.isfinite(value):
        return _rounded(value)
    if isinstance(value, list | dict):
        value = json.dumps(value, default=str)
    if isinstance(value, str) and len(value) > LONGEST_VALUE:
        return value[:LONGEST_VALUE] + "…"
    return value


def _rounded(value: float) -> float | int:
    if value.is_integer():
        return int(value)
    return round(value, 2) if abs(value) >= 1 else float(f"{value:.4g}")


def show_notes(catalog: DataSchema, query: str) -> str:
    """What is known about the source, and the tables and columns of the query: units,
    and what codes mean."""
    used = set(re.findall(r"\w+", query.casefold()))
    notes = []
    for table in catalog.tables:
        if table.name.casefold() not in used:
            continue
        if table.description:
            notes.append(f"{table.name}: {one_line(table.description)}")
        notes += [
            f"{table.name}.{column.name}: {one_line(column.description)}"
            for column in table.columns
            if column.description and column.name.casefold() in used
        ]
    return "\n".join(
        filter(None, [about_source(catalog.description), *notes[:MOST_NOTES]])
    )
