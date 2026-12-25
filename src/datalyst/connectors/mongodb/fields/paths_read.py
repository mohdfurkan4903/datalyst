from collections.abc import Iterable, Iterator
from typing import Any

from datalyst.connectors.mongodb.fields.expressions import (
    filter_conditions,
    paths_in_expression,
)
from datalyst.connectors.mongodb.fields.stages import every_stage, only_shows_or_hides

JOIN_FIELDS = ("localField", "foreignField", "connectFromField", "connectToField")


def paths_read(pipeline: Any) -> Iterator[str]:
    """Every field path the query reads, in the order it is written."""
    for stage, options in every_stage(pipeline):
        yield from _paths_read_by(stage, options)


def _paths_read_by(stage: str, options: Any) -> Iterable[str]:
    match stage:
        case "$match":
            return _paths_in_filter(options)
        case "$sort" if isinstance(options, dict):
            return [*options, *paths_in_expression(list(options.values()))]
        case "$project" if isinstance(options, dict):
            return _paths_in_projection(options)
        case "$lookup" | "$graphLookup":
            return _paths_in_join(options)
        case "$count" | "$unset" | "$search" | "$vectorSearch":
            return []
        case "$facet" | "$unionWith":  # every_stage gives their inner stages
            return []
    return paths_in_expression(options)


def _paths_in_filter(match_filter: Any) -> Iterator[str]:
    for name, condition in filter_conditions(match_filter):
        if name == "$expr":
            yield from paths_in_expression(condition)
        elif not name.startswith("$") and not _asks_whether_it_exists(condition):
            yield name


def _asks_whether_it_exists(condition: Any) -> bool:
    """Such a question is fine for a field that doesn't."""
    return isinstance(condition, dict) and "$exists" in condition


def _paths_in_projection(projection: dict[str, Any]) -> Iterator[str]:
    for name, projected in projection.items():
        if only_shows_or_hides(projected):
            yield name
        else:
            yield from paths_in_expression(projected)


def _paths_in_join(options: dict[str, Any]) -> Iterator[str]:
    for option in JOIN_FIELDS:
        if isinstance(options.get(option), str):
            yield options[option]
    yield from paths_in_expression([options.get("let"), options.get("startWith")])
