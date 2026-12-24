"""Refuses pipelines that could do more than read this database."""

from typing import Any

from datalyst.core.exceptions import UnsafeQueryError

READING_STAGES = frozenset(
    {
        "$addFields",
        "$bucket",
        "$bucketAuto",
        "$count",
        "$densify",
        "$facet",
        "$fill",
        "$geoNear",
        "$graphLookup",
        "$group",
        "$limit",
        "$lookup",
        "$match",
        "$project",
        "$redact",
        "$replaceRoot",
        "$replaceWith",
        "$sample",
        "$search",
        "$set",
        "$setWindowFields",
        "$skip",
        "$sort",
        "$sortByCount",
        "$unionWith",
        "$unset",
        "$unwind",
        "$vectorSearch",
    }
)
JAVASCRIPT = frozenset({"$function", "$accumulator", "$where"})
# The stages that read another collection, and the option that names it.
COLLECTION_OPTIONS = {"$lookup": "from", "$graphLookup": "from", "$unionWith": "coll"}


def refuse_unsafe(pipeline: Any) -> None:
    """Only stages that are known to only read are allowed, at any depth."""
    if not isinstance(pipeline, list):
        raise UnsafeQueryError("A pipeline must be a list of stages.")
    for stage in pipeline:
        if not isinstance(stage, dict) or len(stage) != 1:
            raise UnsafeQueryError("Each stage must be an object with one $operator.")
        [(name, options)] = stage.items()
        if name not in READING_STAGES:
            raise UnsafeQueryError(f"The stage {name} is not allowed.")
        _refuse_javascript(options)
        if name in COLLECTION_OPTIONS:
            _refuse_unsafe_collection(name, options)
        if name == "$facet" and not isinstance(options, dict):
            raise UnsafeQueryError("$facet takes an object of pipelines.")
        for inner_pipeline in _inner_pipelines(name, options):
            refuse_unsafe(inner_pipeline)


def other_collections(pipeline: list[dict[str, Any]]) -> list[str]:
    """Those that a safe pipeline reads besides its own."""
    collections = []
    for stage in pipeline:
        [(name, options)] = stage.items()
        if name in COLLECTION_OPTIONS:
            collection = _collection_read(name, options)
            if collection is not None:
                collections.append(collection)
        for inner_pipeline in _inner_pipelines(name, options):
            collections += other_collections(inner_pipeline)
    return collections


def _refuse_unsafe_collection(stage: str, options: Any) -> None:
    is_short_form = stage == "$unionWith" and isinstance(options, str)
    if not is_short_form and not isinstance(options, dict):
        raise UnsafeQueryError(f"{stage} takes an object.")
    collection = _collection_read(stage, options)
    if collection is None:
        return
    if not isinstance(collection, str):
        raise UnsafeQueryError(f"{stage} can only read this database.")
    if collection.startswith("system."):
        raise UnsafeQueryError("System collections can't be read.")


def _collection_read(stage: str, options: Any) -> Any:
    if isinstance(options, str):  # {$unionWith: "customers"}
        return options
    return options.get(COLLECTION_OPTIONS[stage])


def _inner_pipelines(stage: str, options: Any) -> list[Any]:
    if stage == "$facet":
        return list(options.values())
    reads_another = stage in COLLECTION_OPTIONS and isinstance(options, dict)
    if reads_another and "pipeline" in options:
        return [options["pipeline"]]
    return []


def _refuse_javascript(value: Any) -> None:
    if isinstance(value, dict):
        for name, inner in value.items():
            if name in JAVASCRIPT:
                raise UnsafeQueryError(f"{name} is not allowed: it runs JavaScript.")
            _refuse_javascript(inner)
    elif isinstance(value, list):
        for inner in value:
            _refuse_javascript(inner)
