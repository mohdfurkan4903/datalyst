"""MongoDB 6.0 and later, including MongoDB Atlas.

The model writes queries as in the MongoDB shell. They are parsed here (never
run as JavaScript) and sent as an aggregation made only of stages that read,
on top of the read-only user an administrator should give Datalyst.
"""

import time
from collections.abc import Sequence
from contextlib import closing

from datalyst.connectors.connection import ConnectionSettings
from datalyst.connectors.mongodb.connection import MongoConnection
from datalyst.connectors.mongodb.connection_options import (
    database_name,
    refuse_system_databases,
)
from datalyst.connectors.mongodb.documents import (
    at_path,
    documents_as_table,
    plain_value,
    take_documents,
)
from datalyst.connectors.mongodb.errors import ERRORS
from datalyst.connectors.mongodb.field_check import FieldCheck
from datalyst.connectors.mongodb.guide import GUIDE
from datalyst.connectors.mongodb.introspection import build_table, fingerprint
from datalyst.connectors.mongodb.query import parse_query
from datalyst.connectors.mongodb.reader import MongoReader
from datalyst.connectors.mongodb.statistics import MongoStatistics
from datalyst.core.exceptions import QueryExecutionError, query_failed
from datalyst.core.interfaces import DataSource
from datalyst.core.models import (
    ColumnRef,
    ColumnStats,
    Containment,
    DataSchema,
    QueryResult,
    Table,
    TableFingerprint,
    TableRef,
    ValueCount,
)


class MongoDataSource(DataSource):
    query_language = "MongoDB"
    code_language = "javascript"
    sql_dialect = "mongodb"
    text_date_function = "$dateFromString"
    row_limit_syntax = "{ $limit: n }"
    table_rule = "Name collections without their database, e.g. db.orders."
    query_guide = GUIDE

    def __init__(
        self,
        url: str | ConnectionSettings,
        *,
        timeout_seconds: float = 30,
        max_rows: int = 1000,
        include_schemas: list[str] | None = None,
        pool_max_size: int = 5,
        connect_timeout_seconds: float = 10,
        learn_ssh_host_key: bool = False,
    ) -> None:
        settings = (
            url if isinstance(url, ConnectionSettings) else ConnectionSettings(url=url)
        )
        self.default_schema = database_name(settings.url)
        self._databases = list(include_schemas or []) or [self.default_schema]
        refuse_system_databases({self.default_schema, *self._databases})
        timeout_ms = int(timeout_seconds * 1000)
        self._connection = MongoConnection(
            settings,
            timeout_ms=timeout_ms,
            pool_max_size=pool_max_size,
            connect_timeout_seconds=connect_timeout_seconds,
            learn_ssh_host_key=learn_ssh_host_key,
        )
        self._reader = MongoReader(self._connection, self._databases, timeout_ms)
        self._statistics = MongoStatistics(self._connection, self._reader)
        self._field_check = FieldCheck(self._reader)
        self._max_rows = max_rows
        self._version: str | None = None

    @property
    def dialect(self) -> str:
        """What the AI model is told it writes for, version included."""
        if self._version is None:
            try:
                self._version = self._connection.client().server_info()["version"]
            except (*ERRORS, QueryExecutionError):
                return "MongoDB"
        return f"MongoDB {'.'.join(self._version.split('.')[:2])}"

    @property
    def learned_ssh_host_key(self) -> str | None:
        tunnel = self._connection.tunnel
        return tunnel.learned_host_key if tunnel else None

    def check(self) -> None:
        if self._connection.tunnel is not None:
            self._connection.tunnel.check_remote()
        try:
            self._connection.client().admin.command("ping")
            found = self._reader.list_collections()
        except ERRORS as e:
            raise QueryExecutionError(self._connection.explain(e)) from e
        if not found:
            raise QueryExecutionError(
                f"The database '{', '.join(self._databases)}' has no collections this "
                "user can see. MongoDB doesn't say when a database doesn't exist: "
                "check its name (capital letters count) and the user's rights."
            )

    def close(self) -> None:
        self._connection.close()

    def validate(self, query: str) -> str:
        parse_query(query)
        return query.strip().rstrip(";").strip()

    def execute(self, query: str) -> QueryResult:
        parsed = parse_query(query)
        database = parsed.database or self.default_schema
        if database not in {self.default_schema, *self._databases}:
            raise QueryExecutionError(f"The database '{database}' is not connected.")
        start = time.perf_counter()
        pipeline = [*parsed.pipeline, {"$limit": self._max_rows + 1}]
        try:
            self._field_check.check(database, parsed)
            found = self._reader.aggregate(database, parsed.collection, pipeline)
            with closing(found):
                documents, taken = take_documents(found, self._max_rows)
        except ERRORS as e:
            raise query_failed(self._connection.explain(e)) from e
        if not documents and parsed.count_name:
            documents = [{parsed.count_name: 0}]
        columns, rows = documents_as_table(documents)
        return taken._replace(rows=rows).result(columns, start)

    def get_schema(self) -> DataSchema:
        return DataSchema(tables=self.describe_tables())

    def fingerprints(self) -> list[TableFingerprint]:
        return [
            fingerprint(collection, *self._reader.look_into(collection))
            for collection in self._reader.find_collections()
        ]

    def describe_tables(self, tables: Sequence[TableRef] | None = None) -> list[Table]:
        wanted = None if tables is None else set(tables)
        return [
            build_table(collection, *self._reader.look_into(collection))
            for collection in self._reader.find_collections()
            if wanted is None or collection.ref in wanted
        ]

    def sample_rows(self, table: TableRef, limit: int = 100) -> QueryResult:
        found = self.describe_tables([table])
        if not found:
            raise QueryExecutionError(f"Table {table.qualified_name} does not exist.")
        start = time.perf_counter()
        paths = [column.name for column in found[0].columns]
        documents = self._reader.read(
            table, [{"$sample": {"size": limit}}], f"sample {table.qualified_name}"
        )
        rows = [
            [plain_value(at_path(document, path)) for path in paths]
            for document in documents
        ]
        return QueryResult(
            columns=paths,
            rows=rows,
            row_count=len(rows),
            elapsed_ms=round((time.perf_counter() - start) * 1000, 2),
        )

    def column_stats(self, table: TableRef) -> list[ColumnStats]:
        found = self.describe_tables([table])
        return self._statistics.column_stats(found[0]) if found else []

    def top_values(
        self, column: ColumnRef, limit: int = 50, scan_rows: int = 10_000
    ) -> list[ValueCount]:
        return self._statistics.top_values(column, limit, scan_rows)

    def containment(
        self, child: ColumnRef, parent: ColumnRef, sample_size: int = 1000
    ) -> Containment:
        return self._statistics.containment(child, parent, sample_size)
