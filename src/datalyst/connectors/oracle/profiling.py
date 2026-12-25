from datalyst.connectors.oracle.names import quote, quoted_table
from datalyst.core.models import ColumnRef, TableRef

FULL_SCAN_MAX_ROWS = 50_000
SAMPLE_OVERSHOOT = 20
MIN_SAMPLE_PERCENT = 0.000001
MAX_SAMPLE_PERCENT = 99.0
TEXT_LOB_TYPES = frozenset({"CLOB", "NCLOB"})


def is_big_table(row_estimate: int | None) -> bool:
    return (row_estimate or 0) > FULL_SCAN_MAX_ROWS


def sample_rows_sql(
    table: TableRef, row_estimate: int | None, limit: int, widen: int = 1
) -> str:
    """Rows in a scattered order (a hash of where each is stored), from a
    random part of the table when it is big. DBMS_RANDOM would be simpler, but
    hardened databases take away the right to use it. ``widen`` reads a bigger
    part: Oracle samples runs of blocks, and a small part may hold none."""
    source = quoted_table(table)
    if row_estimate and is_big_table(row_estimate):
        percent = limit * SAMPLE_OVERSHOOT * widen * 100 / row_estimate
        percent = max(MIN_SAMPLE_PERCENT, min(MAX_SAMPLE_PERCENT, percent))
        source += f" SAMPLE BLOCK ({percent:.6f})"
    return (
        f"SELECT t.* FROM {source} t ORDER BY ORA_HASH(t.ROWID) "
        f"FETCH FIRST {int(limit)} ROWS ONLY"
    )


def head_sql(table: TableRef) -> str:
    """The first rows as they come: for views and for tables that can't be
    sorted (LONG columns, external tables). The caller stops reading."""
    return f"SELECT * FROM {quoted_table(table)}"


def top_values_sql(
    column: ColumnRef, data_type: str, scan_rows: int, limit: int
) -> str:
    name = quote(column.column)
    text = (
        f"DBMS_LOB.SUBSTR({name}, 1000)"
        if data_type in TEXT_LOB_TYPES
        else f"TO_CHAR({name})"
    )
    return f"""
        SELECT value AS "value", COUNT(*) AS "count"
        FROM (SELECT {text} AS value FROM {quoted_table(column.table)}
              FETCH FIRST {int(scan_rows)} ROWS ONLY)
        WHERE value IS NOT NULL
        GROUP BY value
        ORDER BY COUNT(*) DESC, value
        FETCH FIRST {int(limit)} ROWS ONLY
        """


def containment_sql(
    child: ColumnRef, parent: ColumnRef, scan_rows: int, sample_size: int
) -> str:
    return f"""
        SELECT COUNT(*) AS "sampled",
               COUNT(CASE WHEN EXISTS (
                   SELECT 1 FROM {quoted_table(parent.table)} p
                   WHERE p.{quote(parent.column)} = cv.v
               ) THEN 1 END) AS "matched"
        FROM (
            SELECT DISTINCT v
            FROM (SELECT {quote(child.column)} AS v FROM {quoted_table(child.table)}
                  FETCH FIRST {int(scan_rows)} ROWS ONLY)
            WHERE v IS NOT NULL
            FETCH FIRST {int(sample_size)} ROWS ONLY
        ) cv
        """
