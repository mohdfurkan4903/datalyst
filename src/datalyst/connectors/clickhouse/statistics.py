import logging

from datalyst.connectors.clickhouse.connection import ClickHouseConnection
from datalyst.connectors.clickhouse.errors import ERRORS
from datalyst.connectors.clickhouse.introspection import key_columns, unwrap
from datalyst.connectors.clickhouse.profiling import (
    STATS_MAX_ROWS,
    CountedColumn,
    column_stats_from,
    containment_sql,
    stats_sql,
    top_values_sql,
)
from datalyst.connectors.clickhouse.reader import ClickHouseReader, StoredTable
from datalyst.core.models import (
    ColumnRef,
    ColumnStats,
    Containment,
    TableRef,
    ValueCount,
)

logger = logging.getLogger(__name__)

# Kinds of types, as the profiler names them.
COUNTED_FAMILIES = ("integer", "text", "uuid")
RANGE_FAMILIES = ("integer", "decimal", "temporal")
# Rows read for each value that is compared.
SCANNED_PER_VALUE = 20


class ClickHouseStatistics:
    def __init__(
        self, connection: ClickHouseConnection, reader: ClickHouseReader
    ) -> None:
        self._connection = connection
        self._reader = reader

    def column_stats(self, table: TableRef) -> list[ColumnStats]:
        """ClickHouse keeps no statistics but counts quickly, and without
        declared keys, knowing which columns are unique is what makes joins
        findable. Of a very big table only the columns it is sorted by, and its
        dates, are read."""
        stored = self._reader.find_table(table)
        if stored is None or not stored.row_count:
            return []
        counted = _columns_to_count(stored, stored.row_count)
        if not counted:
            return []
        try:
            names, taken = self._reader.read(stats_sql(table, counted))
        except ERRORS as e:  # too slow or too big: the sampled rows have to do
            reason = self._connection.explain(e)
            logger.info("No counts for %s: %s", table.qualified_name, reason)
            return []
        [counts] = taken.rows
        return column_stats_from(
            dict(zip(names, counts, strict=True)), counted, stored.row_count
        )

    def top_values(
        self, column: ColumnRef, limit: int, scan_rows: int
    ) -> list[ValueCount]:
        action = f"read values of {column.qualified_name}"
        row_count, in_parts = self._size_and_storage(column.table)
        query = top_values_sql(column, row_count, in_parts, scan_rows, limit)
        _, taken = self._reader.read_or_explain(query, action)
        return [ValueCount(value=value, count=count) for value, count in taken.rows]

    def containment(
        self, child: ColumnRef, parent: ColumnRef, sample_size: int
    ) -> Containment:
        action = f"compare {child.qualified_name} with {parent.qualified_name}"
        row_count, in_parts = self._size_and_storage(child.table)
        scan_rows = sample_size * SCANNED_PER_VALUE
        query = containment_sql(
            child, parent, row_count, in_parts, scan_rows, sample_size
        )
        _, taken = self._reader.read_or_explain(query, action)
        [[sampled, matched]] = taken.rows
        return Containment(sampled=sampled, matched=matched)

    def _size_and_storage(self, table: TableRef) -> tuple[int | None, bool]:
        """How many rows it has, if known, and whether they are kept in parts."""
        stored = self._reader.find_table(table)
        if stored is None:
            return None, False
        return stored.row_count, stored.in_parts


def _columns_to_count(stored: StoredTable, row_count: int) -> list[CountedColumn]:
    # The profiler decides what a type is; imported here as it is the only
    # thing a connector needs from there.
    from datalyst.enrichment.profiler import type_family

    names = [column["name"] for column in stored.columns]
    sorted_by = key_columns(stored.sorting_key, names)
    is_big = row_count > STATS_MAX_ROWS
    counted = []
    for column in stored.columns:
        plain_type, _ = unwrap(column["type"])
        family = type_family(plain_type)
        if column["default_kind"] == "ALIAS" or family == "other":
            continue
        if is_big and column["name"] not in sorted_by and family != "temporal":
            continue
        counted.append(
            CountedColumn(
                column["name"],
                count_values=family in COUNTED_FAMILIES,
                find_range=family in RANGE_FAMILIES,
            )
        )
    return counted
