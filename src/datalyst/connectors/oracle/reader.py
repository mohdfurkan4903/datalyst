import time
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from typing import Any

import oracledb

from datalyst.connectors.oracle.catalog_sql import (
    columns_sql,
    constraints_sql,
    tables_filter,
    tables_sql,
)
from datalyst.connectors.oracle.connection import OracleConnection
from datalyst.connectors.oracle.errors import ERRORS, code_and_text
from datalyst.connectors.oracle.introspection import Catalog
from datalyst.connectors.oracle.query_runner import (
    Answer,
    Parameters,
    run_query,
    run_query_cutting_long_values,
)
from datalyst.core.exceptions import QueryExecutionError, reading_failed
from datalyst.core.models import TableRef

# A read-only transaction can't read a table created or altered in the last few
# seconds (ORA-01466: Oracle matches times to changes in steps of 3 seconds).
CHANGED_TABLE_CODE = "ORA-01466"
CHANGED_TABLE_WAITS = (1, 2, 2)
# Listing a server's tables can take longer than a question may: some versions'
# dictionary views are slow until their first use.
CATALOG_TIMEOUT_SECONDS = 120


class OracleReader:
    def __init__(self, connection: OracleConnection, schemas: Sequence[str]) -> None:
        self._connection = connection
        self._schemas = schemas

    def read(
        self,
        query: str,
        parameters: Parameters | None = None,
        limit: int | None = None,
    ) -> Answer:
        """All rows without a ``limit``."""
        return self._read_with(
            lambda cursor: run_query(cursor, query, parameters, limit)
        )

    def read_cutting_long_values(self, query: str, limit: int) -> Answer:
        return self._read_with(
            lambda cursor: run_query_cutting_long_values(cursor, query, limit)
        )

    def fetch(
        self, query: str, parameters: Parameters | None, action: str
    ) -> list[dict[str, Any]]:
        try:
            return self.read(query, parameters).as_dicts()
        except ERRORS as e:
            raise reading_failed(self._connection.explain(e), action) from e

    def read_catalog(self, tables: Sequence[TableRef] | None = None) -> Catalog:
        where, values = tables_filter(self._schemas, tables)
        try:
            with (
                self._connection.lease() as leased,
                leased.cursor() as cursor,
                _time_for_the_catalog(leased),
            ):
                return Catalog(
                    tables=run_query(cursor, tables_sql(where), values).as_dicts(),
                    columns=run_query(cursor, columns_sql(where), values).as_dicts(),
                    constraints=run_query(
                        cursor, constraints_sql(where), values
                    ).as_dicts(),
                )
        except ERRORS as e:
            raise reading_failed(self._connection.explain(e), "read the tables") from e

    def _read_with(self, run: Callable[[oracledb.Cursor], Answer]) -> Answer:
        """Waits and tries again while a table is too new to be read."""
        for wait_seconds in CHANGED_TABLE_WAITS:
            try:
                return self._read_once(run)
            except oracledb.DatabaseError as e:
                code, _ = code_and_text(e)
                if code != CHANGED_TABLE_CODE:
                    raise
            time.sleep(wait_seconds)
        return self._read_once(run)

    def _read_once(self, run: Callable[[oracledb.Cursor], Answer]) -> Answer:
        with self._connection.lease() as leased, leased.cursor() as cursor:
            try:
                return run(cursor)
            except ValueError as e:  # from Python's date, which begins with year 1
                raise QueryExecutionError(
                    "The answer has a date that can't be read, such as one before "
                    "year 1. Show it as text with TO_CHAR."
                ) from e


@contextmanager
def _time_for_the_catalog(connection: oracledb.Connection) -> Iterator[None]:
    usual_timeout = connection.call_timeout
    connection.call_timeout = max(usual_timeout, CATALOG_TIMEOUT_SECONDS * 1000)
    try:
        yield
    finally:
        connection.call_timeout = usual_timeout
