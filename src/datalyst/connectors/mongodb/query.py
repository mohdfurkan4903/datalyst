"""A MongoDB shell query as a collection and an aggregation pipeline.

``db.orders.aggregate([...])``, ``find``, ``countDocuments`` and ``distinct``
are understood; each becomes a pipeline of reading stages. Everything that can
write or run JavaScript is refused.
"""

from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any

from datalyst.connectors.mongodb.shell import Reader, ShellError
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
READING_METHODS = frozenset(
    {
        "aggregate",
        "find",
        "findOne",
        "count",
        "countDocuments",
        "estimatedDocumentCount",
        "distinct",
    }
)
# What may follow without changing the result.
IGNORED_ENDINGS = frozenset({"toArray", "pretty", "allowDiskUse", "maxTimeMS"})
COUNT = "count"

Pipeline = list[dict[str, Any]]


@dataclass(frozen=True)
class MongoQuery:
    collection: str
    pipeline: Pipeline
    database: str | None = None  # None: the connection's own
    # A count of nothing is 0, but a pipeline answers it with no row at all.
    count_name: str | None = None
    others: list[str] = field(default_factory=list)

    @property
    def collections(self) -> list[str]:
        return list(dict.fromkeys([self.collection, *self.others]))


def parse_query(text: str) -> MongoQuery:
    try:
        return _parse(text)
    except ShellError as e:
        raise UnsafeQueryError(f"Could not read the query: {e}") from e


def _parse(text: str) -> MongoQuery:
    reader = Reader(text)
    if reader.at_end():
        raise UnsafeQueryError("Query is empty.")
    if reader.name() != "db":
        raise UnsafeQueryError(
            "Write one MongoDB query that reads data, such as "
            "db.orders.aggregate([...])."
        )
    database, collection, method = None, "", ""
    while not reader.peek("("):
        if reader.accept("["):
            part = _name_argument([reader.value()])
            reader.expect("]")
        else:
            reader.expect(".")
            part = reader.name()
            if part == "getSiblingDB" and not collection and reader.peek("("):
                database = _name_argument(reader.arguments())
                continue
            if part == "getCollection" and not collection and reader.peek("("):
                method = _name_argument(reader.arguments())
                continue
        # The last name is the method; those before it the collection's, which
        # may have dots in it.
        collection = f"{collection}.{method}" if collection and method else method
        method = part
    if method not in READING_METHODS or not collection:
        raise UnsafeQueryError(
            f"Only reading is allowed, not {method or 'this'}(). Use "
            "db.<collection>.aggregate([...])."
        )
    pipeline = _pipeline(method, reader.arguments())
    find = method == "find"
    while reader.accept("."):
        ending = reader.name()
        values = reader.arguments()
        if ending in IGNORED_ENDINGS:
            continue
        if ending in ("count", "itcount") and find and not values:
            pipeline.append({"$count": COUNT})
            find = False
            continue
        if not find or len(values) != 1:
            raise UnsafeQueryError(f"{ending}() is not supported here.")
        pipeline.append(_cursor_stage(ending, values[0]))
    while reader.accept(";"):
        pass
    if not reader.at_end():
        raise UnsafeQueryError("Exactly one query is allowed.")
    if method in ("find", "findOne"):
        pipeline = _in_find_order(pipeline)
    if collection.startswith("system."):
        raise UnsafeQueryError("System collections can't be read.")
    others = list(_check(pipeline))
    last = pipeline[-1] if pipeline else {}
    counted = last.get("$count")
    return MongoQuery(
        collection=collection,
        pipeline=pipeline,
        database=database,
        count_name=counted if isinstance(counted, str) else None,
        others=others,
    )


def _name_argument(values: list[Any]) -> str:
    if len(values) != 1 or not isinstance(values[0], str) or not values[0]:
        raise UnsafeQueryError("A database or collection needs its name as a text.")
    return values[0]


def _pipeline(method: str, values: list[Any]) -> Pipeline:
    if method == "aggregate":
        if not values or len(values) > 2:
            raise UnsafeQueryError("aggregate() takes a list of stages.")
        if len(values) == 2 and not isinstance(values[1], dict):
            raise UnsafeQueryError("aggregate() takes one list of stages.")
        stages = values[0] if isinstance(values[0], list) else [values[0]]
        return list(stages)
    if method == "distinct":
        if not values or not isinstance(values[0], str) or len(values) > 2:
            raise UnsafeQueryError("distinct() takes a field's name.")
        name = values[0]
        parts = name.split(".")
        return [
            *_match(values[1:]),
            # Lists on the way are opened one by one; other values stay as they are.
            *({"$unwind": f"${'.'.join(parts[: i + 1])}"} for i in range(len(parts))),
            {"$group": {"_id": f"${name}"}},
            {"$sort": {"_id": 1}},
            {"$project": {"_id": 0, name.replace(".", "_"): "$_id"}},
        ]
    if len(values) > 2:
        raise UnsafeQueryError(f"{method}() takes a filter and the fields to show.")
    if method in ("count", "countDocuments", "estimatedDocumentCount"):
        return [*_match(values[:1]), {"$count": COUNT}]
    stages = _match(values[:1])
    if len(values) == 2 and values[1]:
        stages.append({"$project": values[1]})
    if method == "findOne":
        stages.append({"$limit": 1})
    return stages


def _match(values: list[Any]) -> Pipeline:
    if values and not isinstance(values[0], dict):
        raise UnsafeQueryError("A filter must be an object, such as {status: 'paid'}.")
    return [{"$match": values[0]}] if values and values[0] else []


def _cursor_stage(ending: str, value: Any) -> dict[str, Any]:
    if ending in ("sort", "limit", "skip"):
        return {f"${ending}": value}
    if ending in ("project", "projection"):
        return {"$project": value}
    raise UnsafeQueryError(f"{ending}() is not supported.")


def _in_find_order(pipeline: Pipeline) -> Pipeline:
    """find() sorts, skips and limits in this order however it is written, and
    picks the fields to show last. skip(0) and limit(0) mean no limit."""
    order = ("$match", "$sort", "$skip", "$limit", "$count", "$project")
    kept = [
        stage
        for stage in pipeline
        if not (stage.keys() & {"$skip", "$limit"} and not next(iter(stage.values())))
    ]
    return sorted(kept, key=lambda stage: order.index(next(iter(stage))))


def _check(pipeline: Any) -> Iterator[str]:
    """Refuse stages that aren't known to only read, anywhere in the pipeline.
    Gives the other collections it reads."""
    if not isinstance(pipeline, list):
        raise UnsafeQueryError("A pipeline must be a list of stages.")
    for stage in pipeline:
        if not isinstance(stage, dict) or len(stage) != 1:
            raise UnsafeQueryError("Each stage must be an object with one $operator.")
        [(name, value)] = stage.items()
        if name not in READING_STAGES:
            raise UnsafeQueryError(f"The stage {name} is not allowed.")
        _refuse_javascript(value)
        if name in ("$lookup", "$graphLookup", "$unionWith"):
            yield from _check_other(name, value)
        elif name == "$facet":
            if not isinstance(value, dict):
                raise UnsafeQueryError("$facet takes an object of pipelines.")
            for inner in value.values():
                yield from _check(inner)


def _check_other(name: str, value: Any) -> Iterator[str]:
    if name == "$unionWith":
        value = {"coll": value} if isinstance(value, str) else value
    if not isinstance(value, dict):
        raise UnsafeQueryError(f"{name} takes an object.")
    other = value.get("coll" if name == "$unionWith" else "from")
    if other is not None:
        if not isinstance(other, str):
            raise UnsafeQueryError(f"{name} can only read this database.")
        if other.startswith("system."):
            raise UnsafeQueryError("System collections can't be read.")
        yield other
    if "pipeline" in value:
        yield from _check(value["pipeline"])


def _refuse_javascript(value: Any) -> None:
    if isinstance(value, dict):
        for key, inner in value.items():
            if key in JAVASCRIPT:
                raise UnsafeQueryError(f"{key} is not allowed: it runs JavaScript.")
            _refuse_javascript(inner)
    elif isinstance(value, list):
        for inner in value:
            _refuse_javascript(inner)
