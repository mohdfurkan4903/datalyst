"""The pipelines that a collection's methods stand for."""

from typing import Any

from datalyst.core.exceptions import UnsafeQueryError

COUNTING_METHODS = frozenset({"count", "countDocuments", "estimatedDocumentCount"})
READING_METHODS = COUNTING_METHODS | {"aggregate", "distinct", "find", "findOne"}
COUNT_COLUMN = "count"
# find() sorts, skips and limits in this order however it is written, and picks
# the fields to show last.
FIND_ORDER = ("$match", "$sort", "$skip", "$limit", "$count", "$project")

Pipeline = list[dict[str, Any]]


def stages_of(method: str, arguments: list[Any]) -> Pipeline:
    if method == "aggregate":
        return _aggregate(arguments)
    if method == "distinct":
        return _distinct(arguments)
    if len(arguments) > 2:
        raise UnsafeQueryError(f"{method}() takes a filter and the fields to show.")
    filter_stages = _filter_stages(arguments[:1])
    if method in COUNTING_METHODS:
        return [*filter_stages, {"$count": COUNT_COLUMN}]
    shown_fields = [{"$project": fields} for fields in arguments[1:] if fields]
    only_first = [{"$limit": 1}] if method == "findOne" else []
    return [*filter_stages, *shown_fields, *only_first]


def _aggregate(arguments: list[Any]) -> Pipeline:
    if not arguments or len(arguments) > 2:
        raise UnsafeQueryError("aggregate() takes a list of stages.")
    stages, *options = arguments
    if options and not isinstance(options[0], dict):
        raise UnsafeQueryError("aggregate() takes one list of stages.")
    return list(stages) if isinstance(stages, list) else [stages]


def _distinct(arguments: list[Any]) -> Pipeline:
    if not arguments or not isinstance(arguments[0], str) or len(arguments) > 2:
        raise UnsafeQueryError("distinct() takes a field's name.")
    field, *match_filter = arguments
    names = field.split(".")
    paths_to_field = [".".join(names[:length]) for length in range(1, len(names) + 1)]
    return [
        *_filter_stages(match_filter),
        # Lists on the way are opened one by one; other values stay as they are.
        *({"$unwind": f"${path}"} for path in paths_to_field),
        {"$group": {"_id": f"${field}"}},
        {"$sort": {"_id": 1}},
        {"$project": {"_id": 0, field.replace(".", "_"): "$_id"}},
    ]


def _filter_stages(match_filter: list[Any]) -> Pipeline:
    """None when there is no filter, or an empty one."""
    if not match_filter:
        return []
    [conditions] = match_filter
    if not isinstance(conditions, dict):
        raise UnsafeQueryError("A filter must be an object, such as {status: 'paid'}.")
    return [{"$match": conditions}] if conditions else []


def cursor_stage(ending: str, value: Any) -> dict[str, Any]:
    """The stage for .sort(...), .limit(...) and so on after find()."""
    if ending in ("sort", "limit", "skip"):
        return {f"${ending}": value}
    if ending in ("project", "projection"):
        return {"$project": value}
    raise UnsafeQueryError(f"{ending}() is not supported.")


def in_find_order(pipeline: Pipeline) -> Pipeline:
    kept = [stage for stage in pipeline if not _limits_nothing(stage)]
    return sorted(kept, key=lambda stage: FIND_ORDER.index(next(iter(stage))))


def _limits_nothing(stage: dict[str, Any]) -> bool:
    """skip(0) and limit(0) mean no limit, but the stages refuse a 0."""
    [(name, value)] = stage.items()
    return name in ("$skip", "$limit") and not value
