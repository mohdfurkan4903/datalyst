from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from datalyst.connectors.clickhouse.answers import read_answer
from datalyst.connectors.clickhouse.connection import (
    ClickHouseConnection,
    may_change_setting,
)
from datalyst.connectors.clickhouse.errors import ERRORS
from datalyst.connectors.clickhouse.introspection import (
    Row,
    columns_of_table_sql,
    columns_sql,
    tables_sql,
)
from datalyst.core.exceptions import reading_failed
from datalyst.core.models import TableRef
from datalyst.core.rows import Taken


@dataclass(frozen=True)
class StoredTable:
    """What decides how a table, or a view, can be sampled and counted."""

    engine: str
    row_count: int | None  # None: not known, as for a view
    sorting_key: str
    columns: list[Row]

    @property
    def in_parts(self) -> bool:
        return self.engine.endswith("MergeTree")


class ClickHouseReader:
    """``read`` raises the driver's own errors. The others explain what went
    wrong."""

    def __init__(self, connection: ClickHouseConnection) -> None:
        self._connection = connection

    def read(
        self,
        query: str,
        *,
        max_rows: int | None = None,
        max_bytes: int | None = None,
        settings: dict[str, Any] | None = None,
    ) -> tuple[list[str], Taken]:
        """The names of the columns, and the rows. Settings that the user may not
        change are left out."""
        with self._connection.client_for_query() as client:
            allowed = {
                name: value
                for name, value in (settings or {}).items()
                if may_change_setting(client, name)
            }
            columns, taken = read_answer(
                client, query, allowed, max_rows=max_rows, max_bytes=max_bytes
            )
            if not columns:
                # An answer without rows comes without names. "limit" would also
                # cut the list of columns.
                allowed.pop("limit", None)
                _, described = read_answer(
                    client, f"DESCRIBE TABLE ({query}\n)", allowed
                )
                columns = [row[0] for row in described.rows]
            return columns, taken

    def read_or_explain(
        self,
        query: str,
        action: str,
        *,
        max_rows: int | None = None,
        settings: dict[str, Any] | None = None,
    ) -> tuple[list[str], Taken]:
        """``action`` completes the error's "Could not ..."."""
        try:
            return self.read(query, max_rows=max_rows, settings=settings)
        except ERRORS as e:
            raise reading_failed(self._connection.explain(e), action) from e

    def read_catalog(
        self, databases: Sequence[str], tables: Sequence[TableRef] | None = None
    ) -> tuple[list[Row], list[Row]]:
        """The tables, and the columns of all of them. An empty list of databases
        means every one, and no list of tables means all in them."""
        return (
            self._read_by_name(tables_sql(databases, tables), "read schema"),
            self._read_by_name(columns_sql(databases, tables), "read schema"),
        )

    def find_table(self, table: TableRef) -> StoredTable | None:
        action = f"find {table.qualified_name}"
        found = self._read_by_name(tables_sql([table.schema_name], [table]), action)
        if not found:
            return None
        return StoredTable(
            engine=found[0]["engine"],
            row_count=found[0]["total_rows"],
            sorting_key=found[0]["sorting_key"],
            columns=self._read_by_name(columns_of_table_sql(table), action),
        )

    def _read_by_name(self, query: str, action: str) -> list[Row]:
        columns, taken = self.read_or_explain(query, action)
        return [dict(zip(columns, row, strict=True)) for row in taken.rows]
