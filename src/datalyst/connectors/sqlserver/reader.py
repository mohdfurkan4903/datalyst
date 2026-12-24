from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from typing import Any

from datalyst.connectors.sqlserver.catalog_queries import (
    RELATION_INFO_SQL,
    columns_sql,
    constraints_sql,
    table_filter,
    tables_sql,
)
from datalyst.connectors.sqlserver.errors import ERRORS
from datalyst.connectors.sqlserver.introspection import TABLE_KINDS, Catalog, Row
from datalyst.connectors.sqlserver.pool import ConnectionPool
from datalyst.core.exceptions import QueryExecutionError, reading_failed
from datalyst.core.models import TableKind, TableRef


class SqlServerReader:
    """Runs the queries Datalyst itself writes, and explains what went wrong."""

    def __init__(
        self,
        pool: ConnectionPool,
        explain: Callable[[BaseException], str],
        schemas: Sequence[str],
    ) -> None:
        self._pool = pool
        self._explain = explain
        self._schemas = schemas

    def read_catalog(self, tables: Sequence[TableRef] | None = None) -> Catalog:
        where, params = table_filter(self._schemas, tables)
        with self._cursor("read the tables") as cursor:
            return Catalog(
                tables=_read_dicts(cursor, tables_sql(where), params),
                columns=_read_dicts(cursor, columns_sql(where), params),
                # Primary and foreign keys are two queries in one.
                constraints=_read_dicts(cursor, constraints_sql(where), params * 2),
            )

    def find_relation(self, table: TableRef) -> tuple[TableKind, int | None]:
        """Whether it is a table or a view, and about how many rows it has."""
        found = self.read_dicts(
            RELATION_INFO_SQL,
            [table.schema_name, table.name],
            f"find {table.qualified_name}",
        )
        if not found:
            raise QueryExecutionError(f"Table {table.qualified_name} does not exist.")
        row_estimate = found[0]["row_estimate"]
        kind = TABLE_KINDS[found[0]["table_type"]]
        if row_estimate is None:
            return kind, None
        return kind, int(row_estimate)

    def read_dicts(self, query: str, params: Sequence[Any], action: str) -> list[Row]:
        with self._cursor(action) as cursor:
            return _read_dicts(cursor, query, params)

    def read_rows(
        self, query: str, params: Sequence[Any], action: str
    ) -> tuple[list[str], list[list]]:
        with self._cursor(action) as cursor:
            return _read_rows(cursor, query, params)

    @contextmanager
    def _cursor(self, action: str) -> Iterator[Any]:
        try:
            with self._pool.lease() as lease, lease.cursor() as cursor:
                yield cursor
        except ERRORS as e:
            raise reading_failed(self._explain(e), action) from e


def _read_rows(
    cursor: Any, query: str, params: Sequence[Any]
) -> tuple[list[str], list[list]]:
    cursor.execute(query, tuple(params))
    columns = [column[0] for column in cursor.description or []]
    return columns, [list(row) for row in cursor.fetchall()]


def _read_dicts(cursor: Any, query: str, params: Sequence[Any]) -> list[Row]:
    columns, rows = _read_rows(cursor, query, params)
    return [dict(zip(columns, row, strict=True)) for row in rows]
