"""Queries that look at the data. ClickHouse keeps rows sorted, so the first
rows of a table are all alike: samples are taken across the whole table."""

from collections.abc import Sequence

from datalyst.core.models import ColumnRef, TableRef

# Reading one column of this many rows is quick; bigger tables are sampled.
WHOLE_COLUMN_MAX_ROWS = 50_000_000
# Up to this size every column is counted for column_stats.
STATS_MAX_ROWS = 10_000_000
SHUFFLE_MAX_ROWS = 100_000
GRANULE_ROWS = 8192  # what ClickHouse reads at the least
GRANULES_SAMPLED = 50
UNIQ_IS_EXACT_UP_TO = 65_536
UNIQ_TOLERANCE = 0.02


def quote(name: str) -> str:
    return "`" + name.replace("\\", "\\\\").replace("`", "\\`") + "`"


def identifier(table: TableRef) -> str:
    return f"{quote(table.schema_name)}.{quote(table.name)}"


def _some_granules(rows: int, granules: int) -> str:
    """A filter keeping whole blocks of rows from all over a MergeTree table.
    It only reads where each row is stored, and always picks the same ones."""
    every = max(1, rows // GRANULE_ROWS // granules)
    return f"cityHash64(_part, intDiv(_part_offset, {GRANULE_ROWS})) % {every} = 0"


def sample_rows_sql(
    table: TableRef, columns: Sequence[str], rows: int | None, limit: int, parts: bool
) -> str:
    """``parts``: a MergeTree table, whose rows know where they are stored."""
    query = f"SELECT {', '.join(map(quote, columns))} FROM {identifier(table)}"
    if parts and rows and rows > SHUFFLE_MAX_ROWS:
        kept = min(rows, GRANULES_SAMPLED * GRANULE_ROWS)
        one_in = max(1, kept // (limit * 4))
        query += (
            f" PREWHERE {_some_granules(rows, GRANULES_SAMPLED)}"
            f" AND rand() % {one_in} = 0"
        )
    elif rows and rows <= SHUFFLE_MAX_ROWS:
        query += " ORDER BY rand()"
    return f"{query} LIMIT {int(limit)}"


def _column_source(column: ColumnRef, rows: int | None, parts: bool, least: int) -> str:
    source = f"SELECT {quote(column.column)} AS v FROM {identifier(column.table)}"
    if rows is not None and rows <= WHOLE_COLUMN_MAX_ROWS:
        return source
    if parts and rows:
        granules = max(GRANULES_SAMPLED, least // GRANULE_ROWS)
        return f"{source} PREWHERE {_some_granules(rows, granules)}"
    return f"{source} LIMIT {int(least)}"


def top_values_sql(
    column: ColumnRef, rows: int | None, parts: bool, scan_rows: int, limit: int
) -> str:
    return f"""
        SELECT toString(assumeNotNull(v)) AS value, count() AS count
        FROM ({_column_source(column, rows, parts, scan_rows)})
        WHERE v IS NOT NULL
        GROUP BY value ORDER BY count DESC, value LIMIT {int(limit)}
        """


def containment_sql(
    child: ColumnRef,
    parent: ColumnRef,
    rows: int | None,
    parts: bool,
    scan_rows: int,
    sample_size: int,
) -> str:
    """How many of the child's values the parent has. Empty values (0, '') are
    left out: ClickHouse tables use them where others have NULL. Ordering by a
    hash makes both uses of the sample see the same values."""
    sample = f"""
        SELECT DISTINCT assumeNotNull(v) AS value
        FROM ({_column_source(child, rows, parts, scan_rows)})
        WHERE v IS NOT NULL AND value != defaultValueOfArgumentType(value)
        ORDER BY cityHash64(value) LIMIT {int(sample_size)}"""
    key = quote(parent.column)
    return f"""
        SELECT (SELECT count() FROM ({sample})) AS sampled,
               (SELECT uniqExact({key}) FROM {identifier(parent.table)}
                WHERE {key} IN ({sample})) AS matched
        """


def stats_sql(table: TableRef, columns: Sequence[tuple[str, bool, bool]]) -> str:
    """Counts for columns given as (name, count its values, find its range)."""
    # Names no column has: an alias hides a column of the same name.
    parts = ["count() AS dl_total"]
    for i, (name, distinct, spread) in enumerate(columns):
        column = quote(name)
        parts.append(f"countIf(isNull({column})) AS dl_nulls_{i}")
        if distinct:
            parts.append(f"uniq({column}) AS dl_uniq_{i}")
        if spread:
            parts.append(f"toString(min({column})) AS dl_low_{i}")
            parts.append(f"toString(max({column})) AS dl_high_{i}")
    return f"SELECT {', '.join(parts)} FROM {identifier(table)}"


def is_unique(distinct: int, total: int) -> bool:
    """``uniq`` is exact for small numbers and off by up to a percent or two
    beyond them."""
    if total <= UNIQ_IS_EXACT_UP_TO:
        return distinct == total
    return distinct >= total * (1 - UNIQ_TOLERANCE)
