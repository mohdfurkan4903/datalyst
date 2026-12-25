from datalyst.core.models import ColumnRef, TableKind, TableRef

FULL_SCAN_MAX_ROWS = 50_000
SAMPLE_OVERSHOOT = 20


def quote(name: str) -> str:
    # The driver fills in the parameters by their % signs.
    return "[" + name.replace("]", "]]").replace("%", "%%") + "]"


def identifier(table: TableRef) -> str:
    return f"{quote(table.schema_name)}.{quote(table.name)}"


def sample_rows_sql(
    table: TableRef, kind: TableKind, row_estimate: int | None, limit: int
) -> tuple[str, list[int]]:
    """Random rows for small tables, a random pick from the first rows of big ones."""
    source = identifier(table)
    if kind != TableKind.TABLE:
        return f"SELECT TOP (%s) * FROM {source}", [limit]
    if row_estimate and row_estimate > FULL_SCAN_MAX_ROWS:
        query = (
            f"SELECT TOP (%s) * FROM (SELECT TOP (%s) * FROM {source}) AS head "
            "ORDER BY NEWID()"
        )
        return query, [limit, limit * SAMPLE_OVERSHOOT]
    return f"SELECT TOP (%s) * FROM {source} ORDER BY NEWID()", [limit]


def top_values_sql(column: ColumnRef, scan_rows: int, limit: int) -> tuple[str, list]:
    return (
        f"""
        SELECT TOP (%s) value, COUNT(*) AS count
        FROM (SELECT TOP (%s) CONVERT(nvarchar(4000), {quote(column.column)}) AS value
              FROM {identifier(column.table)}) AS scanned
        WHERE value IS NOT NULL
        GROUP BY value
        ORDER BY count DESC, value
        """,
        [limit, scan_rows],
    )


def containment_sql(
    child: ColumnRef, parent: ColumnRef, scan_rows: int, sample_size: int
) -> tuple[str, list[int]]:
    return (
        f"""
        SELECT COUNT(*) AS sampled, COUNT(found.hit) AS matched
        FROM (
            SELECT DISTINCT TOP (%s) v
            FROM (SELECT TOP (%s) {quote(child.column)} AS v
                  FROM {identifier(child.table)}) AS scanned
            WHERE v IS NOT NULL
        ) AS cv
        OUTER APPLY (
            SELECT TOP (1) 1 AS hit FROM {identifier(parent.table)} AS p
            WHERE p.{quote(parent.column)} = cv.v
        ) AS found
        """,
        [sample_size, scan_rows],
    )
