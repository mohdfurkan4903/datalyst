from collections.abc import Iterable
from typing import Any

from datalyst.connectors.mongodb.fields.stages import (
    every_stage,
    is_plain_join,
    only_shows_or_hides,
)


def names_made(pipeline: Any) -> set[str]:
    """Names the query itself gives to fields. The order of stages is left
    aside, so a name made anywhere counts everywhere."""
    names: set[str] = set()
    for stage, options in every_stage(pipeline):
        names.update(_names_made_by(stage, options))
    return names


def _names_made_by(stage: str, options: Any) -> Iterable[str]:
    match stage:
        case "$count":
            return [str(options)]
        case "$sortByCount":
            return ["count"]
        case "$addFields" | "$set" | "$group" | "$facet":
            return _top_names(options)
        case "$bucket" | "$bucketAuto" | "$setWindowFields" | "$fill":
            return [*_top_names(options.get("output") or {}), "count"]
        case "$project":
            return _top_names(
                name
                for name, projected in options.items()
                if not only_shows_or_hides(projected)
            )
        case "$lookup" | "$graphLookup" if not is_plain_join(stage, options):
            return _names_given_in(options, "as", "depthField")
        case "$geoNear":
            return _names_given_in(options, "distanceField", "includeLocs")
        case "$unwind" if _numbers_the_items(options):
            return _names_given_in(options, "includeArrayIndex")
    return []


def _numbers_the_items(unwind_options: Any) -> bool:
    return isinstance(unwind_options, dict) and bool(
        unwind_options.get("includeArrayIndex")
    )


def _names_given_in(options: dict[str, Any], *option_names: str) -> list[str]:
    return _top_names(options[name] for name in option_names if name in options)


def _top_names(paths: Iterable[Any]) -> list[str]:
    return [str(path).split(".")[0] for path in paths]
