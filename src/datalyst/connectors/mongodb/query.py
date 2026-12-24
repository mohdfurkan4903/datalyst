"""A MongoDB shell query as a collection and an aggregation pipeline.

``db.orders.aggregate([...])``, ``find``, ``countDocuments`` and ``distinct``
are understood; each becomes a pipeline of reading stages. Everything that can
write or run JavaScript is refused.
"""

from dataclasses import dataclass, field
from typing import NamedTuple

from datalyst.connectors.mongodb.methods import (
    READING_METHODS,
    Pipeline,
    cursor_stage,
    in_find_order,
    stages_of,
)
from datalyst.connectors.mongodb.safety import other_collections, refuse_unsafe
from datalyst.connectors.mongodb.shell import Reader, ShellError
from datalyst.core.exceptions import UnsafeQueryError

# What may follow without changing the result.
IGNORED_ENDINGS = frozenset({"toArray", "pretty", "allowDiskUse", "maxTimeMS"})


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
        return _parse(Reader(text))
    except ShellError as e:
        raise UnsafeQueryError(f"Could not read the query: {e}") from e


def _parse(reader: Reader) -> MongoQuery:
    _read_db(reader)
    target = _read_target(reader)
    pipeline = stages_of(target.method, reader.arguments())
    pipeline += _read_endings(reader, target.method)
    _expect_the_end(reader)
    if target.method in ("find", "findOne"):
        pipeline = in_find_order(pipeline)
    if target.collection.startswith("system."):
        raise UnsafeQueryError("System collections can't be read.")
    refuse_unsafe(pipeline)
    return MongoQuery(
        collection=target.collection,
        pipeline=pipeline,
        database=target.database,
        count_name=_count_name(pipeline),
        others=other_collections(pipeline),
    )


def _read_db(reader: Reader) -> None:
    if reader.at_end():
        raise UnsafeQueryError("Query is empty.")
    if reader.name() != "db":
        raise UnsafeQueryError(
            "Write one MongoDB query that reads data, such as "
            "db.orders.aggregate([...])."
        )


class Target(NamedTuple):
    database: str | None
    collection: str
    method: str


def _read_target(reader: Reader) -> Target:
    """What comes between ``db`` and the method's arguments: .orders.find,
    ["orders"].find or .getSiblingDB("shop").getCollection("orders").find."""
    database = None
    names: list[str] = []
    while not reader.peek("("):
        if reader.accept("["):
            names.append(_name_from([reader.value()]))
            reader.expect("]")
            continue
        reader.expect(".")
        name = reader.name()
        is_call_on_db = len(names) <= 1 and reader.peek("(")
        if is_call_on_db and name == "getSiblingDB":
            database = _name_from(reader.arguments())
        elif is_call_on_db and name == "getCollection":
            names = [_name_from(reader.arguments())]
        else:
            names.append(name)

    # The last name is the method. The others are the collection's, which may
    # have dots in it.
    method = names[-1] if names else ""
    collection = ".".join(names[:-1])
    if method not in READING_METHODS or not collection:
        raise UnsafeQueryError(
            f"Only reading is allowed, not {method or 'this'}(). Use "
            "db.<collection>.aggregate([...])."
        )
    return Target(database, collection, method)


def _name_from(arguments: list) -> str:
    if len(arguments) != 1 or not isinstance(arguments[0], str) or not arguments[0]:
        raise UnsafeQueryError("A database or collection needs its name as a text.")
    return arguments[0]


def _read_endings(reader: Reader, method: str) -> Pipeline:
    """The stages for what follows the method, such as .sort({total: -1})."""
    stages: Pipeline = []
    can_be_extended = method == "find"
    while reader.accept("."):
        ending = reader.name()
        arguments = reader.arguments()
        if ending in IGNORED_ENDINGS:
            continue
        is_count = ending in ("count", "itcount") and not arguments
        if not can_be_extended or not (is_count or len(arguments) == 1):
            raise UnsafeQueryError(f"{ending}() is not supported here.")
        if is_count:
            stages += stages_of("count", [])
            can_be_extended = False
        else:
            stages.append(cursor_stage(ending, arguments[0]))
    return stages


def _expect_the_end(reader: Reader) -> None:
    while reader.accept(";"):
        pass
    if not reader.at_end():
        raise UnsafeQueryError("Exactly one query is allowed.")


def _count_name(pipeline: Pipeline) -> str | None:
    """The column that a query which only counts answers with."""
    if not pipeline:
        return None
    name = pipeline[-1].get("$count")
    return name if isinstance(name, str) else None
