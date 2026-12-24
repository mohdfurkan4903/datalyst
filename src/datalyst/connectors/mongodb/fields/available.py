from collections.abc import Mapping

from datalyst.connectors.mongodb.fields.stages import every_stage, is_plain_join
from datalyst.connectors.mongodb.query import MongoQuery

# Each field's path to its type, for the collections a query reads.
Fields = Mapping[str, str]


def query_fields(query: MongoQuery, collections: Mapping[str, Fields]) -> Fields:
    """The fields a query can use: those of each collection it reads, and those
    of joined ones under the name the join gives them."""
    available: dict[str, str] = {}
    for collection in query.collections:
        for path, field_type in collections[collection].items():
            has_other_type = available.get(path, field_type) != field_type
            available[path] = "" if has_other_type else field_type
    for joined_as, collection in joined_collections(query).items():
        available[joined_as] = "array<object>"
        for path, field_type in collections[collection].items():
            available[f"{joined_as}.{path}"] = field_type
    return available


def joined_collections(query: MongoQuery) -> dict[str, str]:
    """The name each plain join gives its documents, and their collection."""
    return {
        options["as"]: options["from"]
        for stage, options in every_stage(query.pipeline)
        if is_plain_join(stage, options)
    }


def value_type(field_type: str) -> str:
    """The type of one value: "date" for "array<date>" and "date in items[]"."""
    field_type = field_type.split(" in ")[0]
    return field_type.removeprefix("array<").removesuffix(">")
