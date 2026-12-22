from datalyst.core.models import ColumnRef, TableKind, TableRef

FULL_SCAN_MAX_ROWS = 50_000
SAMPLE_OVERSHOOT = 20


def quote(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def identifier(table: TableRef) -> str:
    return f"{quote(table.schema_name)}.{quote(table.name)}"


def sample_rows_sql(
    table: TableRef, kind: TableKind, row_estimate: int | None, limit: int
) -> tuple[str, list[int]]:
    """Random rows for small tables, a random pick from the first rows of big ones."""
    source = identifier(table)
    if kind != TableKind.TABLE:
        return f"SELECT * FROM {source} LIMIT ?", [limit]
    if row_estimate is None or row_estimate > FULL_SCAN_MAX_ROWS:
        query = (
            f"SELECT * FROM (SELECT * FROM {source} LIMIT ?) ORDER BY random() LIMIT ?"
        )
        return query, [limit * SAMPLE_OVERSHOOT, limit]
    return f"SELECT * FROM {source} ORDER BY random() LIMIT ?", [limit]


def top_values_sql(
    column: ColumnRef, scan_rows: int, limit: int
) -> tuple[str, list[int]]:
    return (
        f"""
        SELECT CAST(v AS TEXT) AS value, COUNT(*) AS n
        FROM (SELECT {quote(column.column)} AS v FROM {identifier(column.table)}
              LIMIT ?)
        WHERE v IS NOT NULL AND typeof(v) <> 'blob'
        GROUP BY value
        ORDER BY n DESC, value
        LIMIT ?
        """,
        [scan_rows, limit],
    )


def containment_sql(
    child: ColumnRef, parent: ColumnRef, scan_rows: int, sample_size: int
) -> tuple[str, list[int]]:
    # IN reads the parent once (or uses its index); a correlated EXISTS would
    # scan an unindexed parent again for every value.
    return (
        f"""
        SELECT COUNT(*) AS sampled,
               COALESCE(SUM(v IN (
                   SELECT {quote(parent.column)} FROM {identifier(parent.table)}
                   WHERE {quote(parent.column)} IS NOT NULL
               )), 0) AS matched
        FROM (
            SELECT DISTINCT v
            FROM (SELECT {quote(child.column)} AS v FROM {identifier(child.table)}
                  LIMIT ?)
            WHERE v IS NOT NULL
            LIMIT ?
        )
        """,
        [scan_rows, sample_size],
    )
