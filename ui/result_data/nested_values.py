from typing import Any

MOST_COLUMNS = 40
MOST_PARTS = 12


def laid_out(result: dict) -> dict:
    """The result with nested objects spread over columns: an address with a city
    and a country becomes address.city and address.country. Lists become text."""
    columns, rows = list(result["columns"]), [list(row) for row in result["rows"]]
    position = 0
    while position < len(columns):
        keys = _object_keys([row[position] for row in rows])
        if keys and len(columns) + len(keys) <= MOST_COLUMNS:
            # Stays at this position: an object can hold others.
            _spread_objects(columns, rows, position, keys)
        else:
            position += 1
    rows = [[_as_text(value) for value in row] for row in rows]
    return {**result, "columns": columns, "rows": rows}


def _object_keys(cells: list[Any]) -> list[str]:
    """The keys of a column of objects, in order; none for any other column, and
    for objects used as a map, where each has other keys."""
    filled = [cell for cell in cells if cell is not None]
    if not all(isinstance(cell, dict) for cell in filled):
        return []
    keys = list(dict.fromkeys(key for cell in filled for key in cell))
    return keys if len(keys) <= MOST_PARTS else []


def _spread_objects(
    columns: list[str], rows: list[list[Any]], position: int, keys: list[str]
) -> None:
    """Puts one column for each key in the place of the column of objects."""
    here = slice(position, position + 1)
    columns[here] = [f"{columns[position]}.{key}" for key in keys]
    for row in rows:
        cell = row[position] or {}
        row[here] = [cell.get(key) for key in keys]


def _as_text(value: Any) -> Any:
    """["new", "eu"] as "new, eu", and a list of objects as "home: 1; work: 2".
    Lists that go deeper than a line of text can show stay as they are."""
    if not isinstance(value, list) or not all(_is_shallow(item) for item in value):
        return value
    separator = "; " if any(isinstance(item, dict) for item in value) else ", "
    return separator.join(_item_text(item) for item in value)


def _is_shallow(item: Any) -> bool:
    if isinstance(item, dict):
        return not any(isinstance(part, dict | list) for part in item.values())
    return not isinstance(item, list)


def _item_text(item: Any) -> str:
    if isinstance(item, dict):
        return ", ".join(f"{key}: {_word(value)}" for key, value in item.items())
    return _word(item)


def _word(value: Any) -> str:
    if value is None:
        return "none"
    return str(value).lower() if isinstance(value, bool) else str(value)
