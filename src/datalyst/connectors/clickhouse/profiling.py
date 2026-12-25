"""Queries that look at the data. ClickHouse keeps rows sorted, so the first
rows of a table are all alike: samples are taken across the whole table."""

from collections.abc import Sequence
from typing import Any, NamedTuple

from datalyst.core.models import ColumnRef, ColumnStats, TableRef

# Reading one column of this many rows is quick; bigger tables are sampled.
WHOLE_COLUMN_MAX_ROWS = 50_000_000
# Up to this size every column is counted for column_stats.
STATS_MAX_ROWS = 10_000_000
SHUFFLE_MAX_ROWS = 100_000
GRANULE_ROWS = 8192  # what ClickHouse reads at the least
GRANULES_SAMPLED = 50
UNIQ_IS_EXACT_UP_TO = 65_536
UNIQ_TOLERANCE = 0.02


class CountedColumn(NamedTuple):
    name: str
    count_values: bool
    find_range: bool


def quote(name: str) -> str:
    return "`" + name.replace("\\", "\\\\").replace("`", "\\`") + "`"


def identifier(table: TableRef) -> str:
    return f"{quote(table.schema_name)}.{quote(table.name)}"


def _some_granules(row_count: int, granules: int) -> str:
    """A filter keeping whole blocks of rows from all over a MergeTree table.
    It only reads where each row is stored, and always picks the same ones."""
    every = max(1, row_count // GRANULE_ROWS // granules)
    return f"cityHash64(_part, intDiv(_part_offset, {GRANULE_ROWS})) % {every} = 0"


def sample_rows_sql(
    table: TableRef,
    columns: Sequence[str],
    row_count: int | None,
    limit: int,
    in_parts: bool,
) -> str:
    """``in_parts``: a MergeTree table, whose rows know where they are stored."""
    query = f"SELECT {', '.join(map(quote, columns))} FROM {identifier(table)}"
    if row_count and row_count <= SHUFFLE_MAX_ROWS:
        query += " ORDER BY rand()"
    elif row_count and in_parts:
        kept = min(row_count, GRANULES_SAMPLED * GRANULE_ROWS)
        one_in = max(1, kept // (limit * 4))
        query += (
            f" PREWHERE {_some_granules(row_count, GRANULES_SAMPLED)}"
            f" AND rand() % {one_in} = 0"
            # The rows of the parts read first would come first.
            " ORDER BY rand()"
        )
    return f"{query} LIMIT {int(limit)}"


def _column_source(
    column: ColumnRef, row_count: int | None, in_parts: bool, scan_rows: int
) -> str:
    """Reads the column as ``v``: whole, or about ``scan_rows`` rows of it."""
    source = f"SELECT {quote(column.column)} AS v FROM {identifier(column.table)}"
    if row_count is not None and row_count <= WHOLE_COLUMN_MAX_ROWS:
        return source
    if row_count and in_parts:
        granules = max(GRANULES_SAMPLED, scan_rows // GRANULE_ROWS)
        return f"{source} PREWHERE {_some_granules(row_count, granules)}"
    return f"{source} LIMIT {int(scan_rows)}"


def top_values_sql(
    column: ColumnRef,
    row_count: int | None,
    in_parts: bool,
    scan_rows: int,
    limit: int,
) -> str:
    return f"""
        SELECT toString(assumeNotNull(v)) AS value, count() AS count
        FROM ({_column_source(column, row_count, in_parts, scan_rows)})
        WHERE v IS NOT NULL
        GROUP BY value ORDER BY count DESC, value LIMIT {int(limit)}
        """


def containment_sql(
    child: ColumnRef,
    parent: ColumnRef,
    row_count: int | None,
    in_parts: bool,
    scan_rows: int,
    sample_size: int,
) -> str:
    """How many of the child's values the parent has. Empty values (0, '') are
    left out: ClickHouse tables use them where others have NULL. Ordering by a
    hash makes both uses of the sample see the same values."""
    sample = f"""
        SELECT DISTINCT assumeNotNull(v) AS value
        FROM ({_column_source(child, row_count, in_parts, scan_rows)})
        WHERE v IS NOT NULL AND value != defaultValueOfArgumentType(value)
        ORDER BY cityHash64(value) LIMIT {int(sample_size)}"""
    key = quote(parent.column)
    return f"""
        SELECT (SELECT count() FROM ({sample})) AS sampled,
               (SELECT uniqExact({key}) FROM {identifier(parent.table)}
                WHERE {key} IN ({sample})) AS matched
        """


def stats_sql(table: TableRef, columns: Sequence[CountedColumn]) -> str:
    """``column_stats_from`` reads the one row that this gives."""
    # Names no column has: an alias hides a column of the same name.
    counts = ["count() AS dl_total"]
    for index, column in enumerate(columns):
        name = quote(column.name)
        counts.append(f"countIf(isNull({name})) AS dl_nulls_{index}")
        if column.count_values:
            counts.append(f"uniq({name}) AS dl_uniq_{index}")
        if column.find_range:
            counts.append(f"toString(min({name})) AS dl_low_{index}")
            counts.append(f"toString(max({name})) AS dl_high_{index}")
    return f"SELECT {', '.join(counts)} FROM {identifier(table)}"


def column_stats_from(
    counts: dict[str, Any], columns: Sequence[CountedColumn], row_count: int
) -> list[ColumnStats]:
    """``counts`` is the answer to ``stats_sql`` for the same columns."""
    total = counts["dl_total"]
    stats = []
    for index, column in enumerate(columns):
        nulls = counts[f"dl_nulls_{index}"]
        distinct = counts.get(f"dl_uniq_{index}")
        if distinct is not None and is_unique(distinct, total):
            # Rows are counted before old versions are merged away.
            distinct = row_count
        low, high = counts.get(f"dl_low_{index}"), counts.get(f"dl_high_{index}")
        stats.append(
            ColumnStats(
                column=column.name,
                null_fraction=round(nulls / total, 4) if total else None,
                distinct=distinct,
                histogram_bounds=[low, high] if low and high else [],
            )
        )
    return stats


def is_unique(distinct: int, total: int) -> bool:
    """``uniq`` is exact for small numbers and off by up to a percent or two
    beyond them."""
    if total <= UNIQ_IS_EXACT_UP_TO:
        return distinct == total
    return distinct >= total * (1 - UNIQ_TOLERANCE)
