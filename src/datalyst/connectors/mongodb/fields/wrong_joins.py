from collections.abc import Mapping
from typing import Any

from datalyst.connectors.mongodb.fields.available import (
    Fields,
    query_fields,
    value_type,
)
from datalyst.connectors.mongodb.fields.names_made import names_made
from datalyst.connectors.mongodb.fields.stages import every_stage
from datalyst.connectors.mongodb.query import MongoQuery


def wrong_joins(query: MongoQuery, collections: Mapping[str, Fields]) -> list[str]:
    """Joins of an id with a text, which match nothing."""
    made_by_query = names_made(query.pipeline)
    own_fields = {**query_fields(query, collections), **collections[query.collection]}
    problems = []
    for stage, options in every_stage(query.pipeline):
        if stage != "$lookup" or not isinstance(options.get("from"), str):
            continue
        local_field = options.get("localField")
        if not isinstance(local_field, str):
            continue
        if local_field.split(".")[0] in made_by_query:
            continue
        joined_fields = collections[options["from"]]
        if problem := _problem_with_join(options, own_fields, joined_fields):
            problems.append(problem)
    return problems


def _problem_with_join(
    options: dict[str, Any], own_fields: Fields, joined_fields: Fields
) -> str | None:
    local_field, foreign_field = options["localField"], options.get("foreignField")
    local_type = value_type(own_fields.get(local_field, ""))
    foreign_type = value_type(joined_fields.get(str(foreign_field), ""))
    if {local_type, foreign_type} != {"objectId", "string"}:
        return None
    converter = "$toObjectId" if local_type == "string" else "$toString"
    return (
        f'"{local_field}" holds {local_type} values and '
        f'"{options["from"]}.{foreign_field}" {foreign_type} values, so nothing would '
        f"match: convert the first with {converter} in a $set stage (use $convert with "
        "onError: null when some are not ids) and join on the result."
    )
