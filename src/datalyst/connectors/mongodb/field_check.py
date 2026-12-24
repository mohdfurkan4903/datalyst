import time

from datalyst.connectors.mongodb.fields import (
    joined_collections,
    query_fields,
    suggestions,
    unknown_fields,
    wrong_joins,
    wrong_values,
)
from datalyst.connectors.mongodb.introspection import build_table
from datalyst.connectors.mongodb.query import MongoQuery
from datalyst.connectors.mongodb.reader import MongoReader
from datalyst.core.exceptions import QueryExecutionError

FIELDS_KEPT_SECONDS = 300


class FieldCheck:
    """Refuses a query whose fields or values don't fit the collections it reads."""

    def __init__(self, reader: MongoReader) -> None:
        self._reader = reader
        self._kept: dict[tuple[str, str], tuple[float, dict[str, str]]] = {}

    def check(self, database: str, query: MongoQuery) -> None:
        collections = {
            name: self._fields_of(database, name) for name in query.collections
        }
        if not all(collections.values()):
            return  # empty, or not readable: nothing to compare with
        merged = query_fields(query, collections)
        for path in unknown_fields(query, merged):
            if not self._used_anywhere(database, query, path):
                raise QueryExecutionError(
                    f'column "{path}" does not exist in '
                    f"{', '.join(query.collections)}.{suggestions(path, merged)}"
                )
        problems = [*wrong_values(query, merged), *wrong_joins(query, collections)]
        if problems:
            raise QueryExecutionError(" ".join(problems))

    def _used_anywhere(self, database: str, query: MongoQuery, path: str) -> bool:
        first, _, rest = path.partition(".")
        joined = joined_collections(query).get(first)
        if joined and rest:
            return self._reader.has_field(database, joined, rest)
        return any(
            self._reader.has_field(database, name, path) for name in query.collections
        )

    def _fields_of(self, database: str, name: str) -> dict[str, str]:
        """The type of each field by its path."""
        kept_at, fields = self._kept.get((database, name), (None, {}))
        if kept_at is not None and time.monotonic() - kept_at < FIELDS_KEPT_SECONDS:
            return fields
        fields = self._read_fields(database, name)
        self._kept[(database, name)] = (time.monotonic(), fields)
        return fields

    def _read_fields(self, database: str, name: str) -> dict[str, str]:
        for collection in self._reader.list_collections():
            if (collection.database, collection.name) == (database, name):
                table = build_table(collection, *self._reader.look_into(collection))
                return {column.name: column.data_type for column in table.columns}
        raise QueryExecutionError(
            f'relation "{name}" does not exist in the database {database}.'
        )
