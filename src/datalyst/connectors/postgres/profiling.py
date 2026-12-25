from psycopg import sql

from datalyst.connectors.postgres.introspection import Relation
from datalyst.core.models import ColumnRef, TableKind, TableRef

FULL_SCAN_MAX_ROWS = 50_000
SAMPLE_OVERSHOOT = 20
MIN_SAMPLE_PERCENT = 0.01
MAX_SAMPLE_PERCENT = 100.0


def quoted_table(table: TableRef) -> sql.Identifier:
    return _identifier(table.schema_name, table.name)


def _identifier(*names: str) -> sql.Identifier:
    # The driver fills in the parameters by their % signs.
    return sql.Identifier(*(name.replace("%", "%%") for name in names))


def is_big_table(relation: Relation) -> bool:
    is_table = relation.kind == TableKind.TABLE
    return is_table and (relation.row_estimate or 0) > FULL_SCAN_MAX_ROWS


def sample_rows_sql(table: TableRef, relation: Relation, limit: int) -> sql.Composable:
    """Random rows of a small table, rows of random blocks of a big one, and the
    first rows of a view."""
    is_small_table = relation.kind == TableKind.TABLE and not is_big_table(relation)
    order = sql.SQL(" ORDER BY random()") if is_small_table else sql.SQL("")
    return sql.SQL("SELECT * FROM {}{} LIMIT %(limit)s").format(
        _sampled_source(table, relation, limit), order
    )


def first_rows_sql(table: TableRef) -> sql.Composable:
    return sql.SQL("SELECT * FROM {} LIMIT %(limit)s").format(quoted_table(table))


def top_values_sql(
    column: ColumnRef, relation: Relation, scan_rows: int
) -> sql.Composable:
    return sql.SQL(
        """
        SELECT v::text AS value, count(*) AS count
        FROM (SELECT {column} AS v FROM {source} LIMIT %(scan_rows)s) AS scanned
        WHERE v IS NOT NULL
        GROUP BY 1
        ORDER BY 2 DESC, 1
        LIMIT %(limit)s
        """
    ).format(
        column=_identifier(column.column),
        source=_sampled_source(column.table, relation, scan_rows),
    )


def containment_sql(
    child: ColumnRef, child_relation: Relation, parent: ColumnRef, scan_rows: int
) -> sql.Composable:
    return sql.SQL(
        """
        WITH child_values AS (
            SELECT DISTINCT v
            FROM (SELECT {child_column} AS v FROM {child_source}
                  LIMIT %(scan_rows)s) AS scanned
            WHERE v IS NOT NULL
            LIMIT %(sample_size)s
        )
        SELECT count(*) AS sampled,
               count(*) FILTER (
                   WHERE EXISTS (
                       SELECT 1 FROM {parent_table} AS p WHERE p.{parent_column} = cv.v
                   )
               ) AS matched
        FROM child_values AS cv
        """
    ).format(
        child_column=_identifier(child.column),
        child_source=_sampled_source(child.table, child_relation, scan_rows),
        parent_table=quoted_table(parent.table),
        parent_column=_identifier(parent.column),
    )


def _sampled_source(
    table: TableRef, relation: Relation, wanted_rows: int
) -> sql.Composable:
    """A big table is read in part: random blocks with more than ``wanted_rows``."""
    source = quoted_table(table)
    if not is_big_table(relation):
        return source
    percent = wanted_rows * SAMPLE_OVERSHOOT * 100 / relation.row_estimate
    percent = max(MIN_SAMPLE_PERCENT, min(MAX_SAMPLE_PERCENT, percent))
    return sql.SQL("{} TABLESAMPLE SYSTEM ({})").format(
        source, sql.Literal(round(percent, 4))
    )
