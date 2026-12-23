import json
import re
from dataclasses import dataclass, field
from typing import Any

MAX_BAR_ROWS = 50
MAX_LINE_ROWS = 5000
MAX_LINES = 20
MOST_COLUMNS = 40
MOST_PARTS = 12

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


def laid_out(result: dict) -> dict:
    """The result with nested objects spread over columns: an address with a city
    and a country becomes address.city and address.country. Lists become text."""
    columns, rows = list(result["columns"]), [list(row) for row in result["rows"]]
    position = 0
    while position < len(columns):
        cells = [row[position] for row in rows]
        keys = _parts(cells)
        if not keys or len(columns) + len(keys) > MOST_COLUMNS:
            position += 1
            continue
        name = columns[position]
        columns[position : position + 1] = [f"{name}.{key}" for key in keys]
        for row, cell in zip(rows, cells, strict=True):
            row[position : position + 1] = [(cell or {}).get(key) for key in keys]
        # The same place again: an object can hold others.
    rows = [[_listed(value) for value in row] for row in rows]
    return {**result, "columns": columns, "rows": rows}


def _parts(cells: list[Any]) -> list[str]:
    """The keys of a column of objects, in order; none for any other column, and
    for objects used as a map, where each has other keys."""
    held = [cell for cell in cells if cell is not None]
    if not held or not all(isinstance(cell, dict) for cell in held):
        return []
    keys = list(dict.fromkeys(key for cell in held for key in cell))
    return keys if len(keys) <= MOST_PARTS else []


def _listed(value: Any) -> Any:
    """["new", "eu"] as "new, eu", and a list of objects as "home: 1; work: 2"."""
    if not isinstance(value, list) or any(
        isinstance(inner, dict | list)
        for item in value
        for inner in (item.values() if isinstance(item, dict) else (item,))
    ):
        return value  # deeper than a line of text can show
    if any(isinstance(item, dict) for item in value):
        return "; ".join(
            ", ".join(f"{k}: {_word(v)}" for k, v in item.items())
            if isinstance(item, dict)
            else _word(item)
            for item in value
        )
    return ", ".join(map(_word, value))


def _word(value: Any) -> str:
    if value is None:
        return "none"
    return str(value).lower() if isinstance(value, bool) else str(value)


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


# How the server sends the numbers JSON doesn't have.
NOT_FINITE = ("NaN", "Infinity", "-Infinity")


def is_number(value: Any) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool)


def numeric_columns(columns: list[str], rows: list[list[Any]]) -> list[str]:
    found = []
    for index, name in enumerate(columns):
        values = [
            row[index]
            for row in rows
            if row[index] is not None and row[index] not in NOT_FINITE
        ]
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
    if kind == "line" and (
        any(c.lower() == "id" for c in columns)
        or color
        and not _continuous(_values(columns, rows, color))
    ):
        return ChartSpec("none")  # a list of records: lines would mean nothing
    places = [_values(columns, rows, c) for c in (x, color) if c]
    different = len({tuple(map(str, place)) for place in zip(*places, strict=True)})
    if len(rows) > most or different < len(rows):
        return ChartSpec("none")
    return ChartSpec(kind, x=x, y=measures, color=color)


def _continuous(series: list[Any]) -> bool:
    """Whether there are few enough lines to tell apart, with points to join."""
    lines = len(set(map(str, series)))
    return lines <= MAX_LINES and lines < len(series)


def _identifier(name: str) -> bool:
    # The last part of a nested name such as address.geo.lat. A place on a map is
    # no amount either.
    lowered = name.lower().rsplit(".", 1)[-1]
    if lowered in ("lat", "lng", "lon", "long", "latitude", "longitude"):
        return True
    return lowered == "id" or lowered.endswith(("_id", "_no", "_cd", "_code"))


def _values(columns: list[str], rows: list[list[Any]], name: str) -> list[Any]:
    index = columns.index(name)
    return [row[index] for row in rows]
