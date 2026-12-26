from typing import Any

from datalyst.core.models import QueryResult
from datalyst.mcp_server.backend import Backend


def row_limit(backend: Backend, requested: int | None) -> int:
    """What the caller asked for, but never more than the admin allows."""
    most_allowed = backend.config.current().mcp_max_rows
    return min(requested, most_allowed) if requested else most_allowed


def describe_rows(result: QueryResult, limit: int) -> dict[str, Any]:
    """``row_count`` is None when the query found more rows than were read: nobody
    knows how many, and the number that was read looks like the answer."""
    all_rows = result.model_dump(mode="json")["rows"]
    rows = all_rows[:limit]
    return {
        "columns": result.columns,
        "rows": rows,
        "row_count": None if result.more_rows else result.row_count,
        "rows_returned": len(rows),
        "truncated": result.more_rows or len(rows) < len(all_rows),
        "values_cut": result.values_cut,
    }
