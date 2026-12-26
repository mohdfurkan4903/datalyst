import json
from typing import Any

from datalyst.core.models import QueryResult
from datalyst.core.rows import CUT
from datalyst.mcp_server.backend import Backend


def row_limit(backend: Backend, requested: int | None) -> int:
    """What the caller asked for, but never more than the admin allows."""
    most_allowed = backend.config.current().mcp_max_rows
    return min(requested, most_allowed) if requested else most_allowed


# An assistant can hold only so much text. Few rows can be too much too, when they hold
# whole documents.
MOST_CHARACTERS = 200_000
LONGEST_TEXT = 20_000


def describe_rows(result: QueryResult, limit: int) -> dict[str, Any]:
    """``row_count`` is None when the query found more rows than were read: nobody
    knows how many, and the number that was read looks like the answer."""
    all_rows = result.model_dump(mode="json")["rows"]
    rows, texts_cut = _that_fit(all_rows[:limit])
    return {
        "columns": result.columns,
        "rows": rows,
        "row_count": None if result.more_rows else result.row_count,
        "rows_returned": len(rows),
        "truncated": result.more_rows or len(rows) < len(all_rows),
        "values_cut": result.values_cut or texts_cut,
    }


def _that_fit(rows: list[list[Any]]) -> tuple[list[list[Any]], bool]:
    """The first rows, at least one, with long texts cut, and whether any was."""
    kept: list[list[Any]] = []
    characters = 0
    texts_cut = False
    for row in rows:
        short = [_shortened(value) for value in row]
        characters += sum(len(str(value)) for value in short)
        if kept and characters > MOST_CHARACTERS:
            break
        kept.append(short)
        texts_cut = texts_cut or short != row
    return kept, texts_cut


def _shortened(value: Any) -> Any:
    text = value if isinstance(value, str) else None
    if isinstance(value, list | dict):
        text = json.dumps(value, ensure_ascii=False)
    if text is None or len(text) <= LONGEST_TEXT:
        return value
    return text[:LONGEST_TEXT] + CUT
