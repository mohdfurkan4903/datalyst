from collections.abc import Sequence
from typing import Any, NamedTuple

from pymysql.cursors import Cursor, DictCursor, SSCursor

from datalyst.connectors.mysql.catalog_sql import (
    RELATION_INFO_SQL,
    columns_sql,
    constraints_sql,
    tables_filter,
    tables_sql,
)
from datalyst.connectors.mysql.connection import MySQLConnection
from datalyst.connectors.mysql.errors import explain_failure_to
from datalyst.connectors.mysql.introspection import (
    TABLE_KINDS,
    Catalog,
    Relation,
    build_relation,
)
from datalyst.core.exceptions import QueryExecutionError
from datalyst.core.models import TableRef
from datalyst.core.rows import Taken, take_rows


class Answer(NamedTuple):
    columns: list[str]
    taken: Taken


class MySQLReader:
    def __init__(self, connection: MySQLConnection, schemas: Sequence[str]) -> None:
        self._connection = connection
        self._schemas = schemas

    def read_first_rows(self, query: str, limit: int) -> Answer:
        """Reads the rows as they arrive, and leaves the rest at the server."""
        with self._connection.lease() as lease:
            cursor = lease.connection.cursor(SSCursor)
            cursor.execute(query)
            rows = cursor.fetchall_unbuffered() if cursor.description else []
            is_finished = False
            try:
                with lease.connection.refusing_large_rows():
                    taken = take_rows(rows, limit)
                is_finished = not taken.more
            finally:
                if not is_finished:
                    # The rest of a streamed result would have to be read before
                    # the connection could be reused, so drop the connection.
                    cursor._result.unbuffered_active = False  # nothing to finish
                    lease.discard()
            return Answer(_column_names(cursor), taken)

    def read_all(self, query: str, parameters: Sequence[Any], action: str) -> Answer:
        with explain_failure_to(action), self._connection.lease() as lease:
            cursor = lease.connection.cursor()
            cursor.execute(query, parameters)
            rows = [list(row) for row in cursor.fetchall()]
            return Answer(_column_names(cursor), Taken(rows))

    def fetch(
        self, query: str, parameters: Sequence[Any], action: str
    ) -> list[dict[str, Any]]:
        with explain_failure_to(action), self._connection.lease() as lease:
            cursor = lease.connection.cursor(DictCursor)
            return _fetch_all(cursor, query, parameters)

    def read_catalog(self, tables: Sequence[TableRef] | None = None) -> Catalog:
        where, parameters = tables_filter(self._schemas, tables)
        with explain_failure_to("read the tables"), self._connection.lease() as lease:
            cursor = lease.connection.cursor(DictCursor)
            return Catalog(
                tables=_fetch_all(cursor, tables_sql(where), parameters),
                columns=_fetch_all(cursor, columns_sql(where), parameters),
                constraints=_fetch_all(cursor, constraints_sql(where), parameters),
            )

    def find_relation(self, table: TableRef) -> Relation:
        rows = self.fetch(
            RELATION_INFO_SQL,
            [table.schema_name, table.name],
            f"find {table.qualified_name}",
        )
        if not rows or rows[0]["table_type"] not in TABLE_KINDS:
            raise QueryExecutionError(f"Table {table.qualified_name} does not exist.")
        return build_relation(rows[0])


def _fetch_all(
    cursor: DictCursor, query: str, parameters: Sequence[Any]
) -> list[dict[str, Any]]:
    cursor.execute(query, parameters)
    return list(cursor.fetchall())


def _column_names(cursor: Cursor) -> list[str]:
    return [column[0] for column in cursor.description or []]
