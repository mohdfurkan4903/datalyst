import json
import re
from dataclasses import dataclass, field
from typing import Any

MAX_BAR_ROWS = 50
MAX_LINE_ROWS = 5000

_DATE_LIKE = re.compile(r"^(\d{4}-\d{2}(-\d{2})?([ T].*)?|\d{4}-W\d{2}|\d{4}-Q[1-4])$")
# Only digits: 202401 can be January 2024, or an amount or a code.
_DIGITS = re.compile(r"^((?:19|20)\d{2})(0[1-9]|1[0-2])(0[1-9]|[12]\d|3[01])?$")
_DAY_DIGITS = re.compile(_DIGITS.pattern.replace(")?$", ")$"))
_TIME_WORDS = ("year", "month", "date", "day", "week", "period", "quarter")
_YEAR = re.compile(r"^(19|20)\d{2}$")


@dataclass(frozen=True)
class ChartSpec:
    kind: str
    x: str | None = None
    y: list[str] = field(default_factory=list)
    color: str | None = None


def unique_names(columns: list[str]) -> list[str]:
    """Column names with repeats numbered: a query may return two columns called
    "name", but tables and charts need each name once."""
    columns = [column.strip() or "column" for column in columns]
    taken = set(columns)
    names: list[str] = []
    for column in columns:
        name, number = column, 1
        while name in names or (number > 1 and name in taken):
            number += 1
            name = f"{column} ({number})"
        names.append(name)
    return names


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


def is_number(value: Any) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool)


def numeric_columns(columns: list[str], rows: list[list[Any]]) -> list[str]:
    found = []
    for index, name in enumerate(columns):
        values = [row[index] for row in rows if row[index] is not None]
        if values and all(is_number(v) for v in values):
            found.append(name)
    return found


def looks_temporal(name: str, values: list[Any]) -> bool:
    found = [v for v in values if v is not None]
    if not found:
        return False
    hinted = any(word in name.lower() for word in _TIME_WORDS)
    if any(is_number(v) for v in found) and not hinted:
        return False
    digits = _DIGITS if hinted else _DAY_DIGITS
    return all(
        _DATE_LIKE.match(t) or digits.match(t) or (hinted and _YEAR.match(t))
        for t in map(str, found)
    )


def moment(value: Any) -> Any:
    """A point in time as a chart's axis reads it: 202401 is 2024-01, not a
    number between 202400 and 202500."""
    if value is None:
        return None
    text = str(value)
    if found := _DIGITS.match(text):
        return "-".join(part for part in found.groups() if part)
    return text


def choose_chart(columns: list[str], rows: list[list[Any]]) -> ChartSpec:
    if not rows or not columns:
        return ChartSpec("none")
    numbers = numeric_columns(columns, rows)
    if len(rows) == 1 and len(columns) == 1 and numbers:
        return ChartSpec("metric", y=numbers)
    if len(rows) < 2:
        return ChartSpec("none")
    temporal = [c for c in columns if looks_temporal(c, _values(columns, rows, c))]
    labels = [c for c in columns if c not in numbers or c in temporal]
    measures = [c for c in numbers if c not in temporal and not _identifier(c)][:3]
    if not measures or not labels:
        return ChartSpec("none")
    kind, x, most = "bar", labels[0], MAX_BAR_ROWS
    if temporal:
        kind, x, most = "line", temporal[0], MAX_LINE_ROWS
    others = [c for c in labels if c != x]
    color = others[0] if others and len(measures) == 1 else None
    # Each label must have its own place: two customers called Ann would be
    # drawn as one, with the sum of both.
    places = [_values(columns, rows, c) for c in (x, color) if c]
    different = len({tuple(map(str, place)) for place in zip(*places, strict=True)})
    if len(rows) > most or different < len(rows):
        return ChartSpec("none")
    return ChartSpec(kind, x=x, y=measures, color=color)


def _identifier(name: str) -> bool:
    lowered = name.lower()
    return lowered == "id" or lowered.endswith(("_id", "_no", "_cd", "_code"))


def _values(columns: list[str], rows: list[list[Any]], name: str) -> list[Any]:
    index = columns.index(name)
    return [row[index] for row in rows]
