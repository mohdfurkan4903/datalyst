import logging
from collections.abc import Iterable, Sequence
from contextlib import closing
from typing import Any, NamedTuple

import psycopg
from psycopg import sql
from psycopg.rows import dict_row

from datalyst.connectors.postgres.catalog_sql import (
    COLUMN_STATS_SQL,
    COLUMNS_SQL,
    CONSTRAINTS_SQL,
    FINGERPRINTS_SQL,
    RELATION_INFO_SQL,
    SAMPLE_MAX_DISTINCT,
    SAMPLE_VALUES_SQL,
    tables_filter,
)
from datalyst.connectors.postgres.connection import PostgresConnection
from datalyst.connectors.postgres.errors import reading_failed
from datalyst.connectors.postgres.introspection import (
    Catalog,
    Relation,
    build_relation,
)
from datalyst.connectors.postgres.long_values import cut_sql, long_positions
from datalyst.connectors.postgres.result_columns import describe_columns
from datalyst.core.exceptions import QueryExecutionError
from datalyst.core.models import TableRef
from datalyst.core.rows import Taken, put_back, take_rows

logger = logging.getLogger(__name__)

Parameters = dict[str, Any]
Row = dict[str, Any]


class Answer(NamedTuple):
    columns: list[str]
    taken: Taken


class PostgresReader:
    def __init__(
        self,
        connection: PostgresConnection,
        schemas: Iterable[str],
        *,
        with_sample_values: bool,
    ) -> None:
        self._connection = connection
        self._schemas = set(schemas)
        self._with_sample_values = with_sample_values

    def read_cutting_long_values(self, query: str, limit: int) -> Answer:
        with self._connection.read_only_cursor() as cursor:
            columns = describe_columns(cursor.connection, query)
            cut_positions = long_positions(columns)
            if cut_positions:
                query = cut_sql(query, columns, cut_positions)
            # Streamed: a plain execute would first hold every row in memory.
            with closing(cursor.stream(query)) as rows:
                taken = take_rows(put_back(rows, cut_positions, len(columns)), limit)
        return Answer([column.name for column in columns], taken)

    def fetch(
        self, query: str | sql.Composable, parameters: Parameters, action: str
    ) -> list[Row]:
        try:
            with self._connection.read_only_cursor(dict_row) as cursor:
                return cursor.execute(query, parameters).fetchall()
        except psycopg.Error as e:
            raise reading_failed(e, action) from e

    def read_fingerprints(self) -> list[Row]:
        parameters = tables_filter(self._schemas, None)
        return self.fetch(FINGERPRINTS_SQL, parameters, "read the tables")

    def read_catalog(self, tables: Sequence[TableRef] | None = None) -> Catalog:
        parameters = tables_filter(self._schemas, tables)
        try:
            with self._connection.read_only_cursor(dict_row) as cursor:
                return Catalog(
                    columns=cursor.execute(COLUMNS_SQL, parameters).fetchall(),
                    constraints=cursor.execute(CONSTRAINTS_SQL, parameters).fetchall(),
                    sample_values=self._read_sample_values(cursor, parameters),
                )
        except psycopg.Error as e:
            raise QueryExecutionError(f"Could not read the tables: {e}") from e

    def find_relation(self, table: TableRef) -> Relation:
        rows = self.fetch(
            RELATION_INFO_SQL,
            {"schema": table.schema_name, "table": table.name},
            f"find {table.qualified_name}",
        )
        if not rows:
            raise QueryExecutionError(f"Table {table.qualified_name} does not exist.")
        return build_relation(rows[0])

    def read_column_stats(self, table: TableRef) -> list[Row]:
        return self.fetch(
            COLUMN_STATS_SQL,
            {"schema": table.schema_name, "table": table.name},
            f"read statistics for {table.qualified_name}",
        )

    def _read_sample_values(
        self, cursor: psycopg.Cursor, parameters: Parameters
    ) -> list[Row]:
        """The tables can be described without them, so a failure is only logged."""
        if not self._with_sample_values:
            return []
        try:
            with cursor.connection.transaction():
                cursor.execute(
                    SAMPLE_VALUES_SQL,
                    {**parameters, "max_distinct": SAMPLE_MAX_DISTINCT},
                )
                return cursor.fetchall()
        except psycopg.Error as e:
            logger.warning("Skipping column sample values: %s", e)
            return []
