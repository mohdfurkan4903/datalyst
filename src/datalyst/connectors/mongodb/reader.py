from collections.abc import Iterator
from typing import Any

from bson.codec_options import CodecOptions, DatetimeConversion
from bson.raw_bson import RawBSONDocument
from pymongo.database import Database
from pymongo.errors import ExecutionTimeout, OperationFailure

from datalyst.connectors.mongodb.connection import MongoConnection
from datalyst.connectors.mongodb.documents import unpack_raw
from datalyst.connectors.mongodb.errors import ERRORS, NOT_ALLOWED
from datalyst.connectors.mongodb.introspection import Collection
from datalyst.connectors.mongodb.shape import Shape
from datalyst.connectors.mongodb.unique_fields import uniquely_indexed_fields
from datalyst.core.exceptions import QueryExecutionError, reading_failed
from datalyst.core.models import TableRef

# Documents read from each end of a collection to learn its fields.
SHAPE_DOCUMENTS = 200
SHAPE_BYTES = 8_000_000
# How long to look for a field no read document has, before calling it missing.
FIELD_SEARCH_MS = 2000
RAW = CodecOptions(
    document_class=RawBSONDocument,
    datetime_conversion=DatetimeConversion.DATETIME_AUTO,
)
OLDEST_FIRST = {"$sort": {"_id": 1}}
NEWEST_FIRST = {"$sort": {"_id": -1}}


class MongoReader:
    """``read``, ``find_collections`` and ``look_into`` explain what went wrong. The
    others raise the driver's own errors."""

    def __init__(
        self, connection: MongoConnection, databases: list[str], timeout_ms: int
    ) -> None:
        self._connection = connection
        self._databases = databases
        self._timeout_ms = timeout_ms

    def aggregate(
        self, database: str, collection: str, pipeline: list, *, raw: bool = False
    ) -> Iterator[Any]:
        source = self._connection.client()[database][collection]
        if raw:
            source = source.with_options(codec_options=RAW)
        with source.aggregate(pipeline, maxTimeMS=self._timeout_ms) as cursor:
            yield from cursor

    def read(self, table: TableRef, pipeline: list, action: str) -> list[dict]:
        try:
            return list(self.aggregate(table.schema_name, table.name, pipeline))
        except ERRORS as e:
            raise reading_failed(self._connection.explain(e), action) from e

    def count(self, table: TableRef) -> int:
        source = self._connection.client()[table.schema_name][table.name]
        return source.estimated_document_count(maxTimeMS=self._timeout_ms)

    def unique_indexed(self, table: TableRef) -> set[str]:
        try:
            source = self._connection.client()[table.schema_name][table.name]
            return uniquely_indexed_fields(source.list_indexes())
        except ERRORS:
            return set()  # a view, or not allowed to list them

    def has_field(self, database: str, collection: str, path: str) -> bool:
        """Whether any document has the field: a rare one may be missing from
        those read. A search that finds nothing in time counts as a no."""
        try:
            found = self._connection.client()[database][collection].find_one(
                {path: {"$exists": True}}, {"_id": 1}, max_time_ms=FIELD_SEARCH_MS
            )
        except ExecutionTimeout:
            return False
        return found is not None

    def find_collections(self) -> list[Collection]:
        try:
            return self.list_collections()
        except ERRORS as e:
            raise reading_failed(self._connection.explain(e), "read the tables") from e

    def list_collections(self) -> list[Collection]:
        found = [
            _collection(database, listed)
            for database in self._databases
            for listed in _list_collections(self._connection.client()[database])
            if not listed["name"].startswith("system.")
        ]
        return sorted(found, key=lambda c: (c.database, c.name))

    def look_into(self, collection: Collection) -> tuple[Shape, int | None]:
        """Its fields, and about how many documents it has: None for a view."""
        try:
            count = None if collection.kind == "view" else self.count(collection.ref)
            documents = [
                document
                for order in _reading_orders(collection, count)
                for document in self._some_documents(collection, order)
            ]
        except ERRORS as e:
            if isinstance(e, OperationFailure) and e.code == NOT_ALLOWED:
                return Shape(), None  # listed, but this user may not read it
            raise QueryExecutionError(
                f"Could not read {collection.ref.qualified_name}: "
                f"{self._connection.explain(e)}"
            ) from e
        return Shape.of(documents), count

    def _some_documents(
        self, collection: Collection, order: list[dict]
    ) -> Iterator[dict]:
        size = 0
        pipeline = [*order, {"$limit": SHAPE_DOCUMENTS}]
        for document in self.aggregate(
            collection.database, collection.name, pipeline, raw=True
        ):
            yield unpack_raw(document)
            size += len(document.raw)
            if size > SHAPE_BYTES:
                break


def _reading_orders(collection: Collection, count: int | None) -> list[list[dict]]:
    if collection.kind != "collection":
        return [[]]  # not sorted by _id: slow
    if (count or 0) <= SHAPE_DOCUMENTS:
        return [[OLDEST_FIRST]]
    return [[OLDEST_FIRST], [NEWEST_FIRST]]


def _list_collections(database: Database) -> list[dict[str, Any]]:
    try:
        return list(database.list_collections())
    except OperationFailure as e:
        if e.code != NOT_ALLOWED:
            raise
        # A user with rights on some collections may only see their names.
        return list(
            database.list_collections(nameOnly=True, authorizedCollections=True)
        )


def _collection(database: str, listed: dict[str, Any]) -> Collection:
    validator = listed.get("options", {}).get("validator", {})
    rules = validator.get("$jsonSchema") if isinstance(validator, dict) else None
    return Collection(
        database=database,
        name=listed["name"],
        kind=listed.get("type", "collection"),
        rules=rules if isinstance(rules, dict) else {},
    )
