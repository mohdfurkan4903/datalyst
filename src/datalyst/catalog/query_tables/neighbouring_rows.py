"""Finds rows before or after that ClickHouse makes up where there are none."""

import sqlglot
from sqlglot import exp
from sqlglot.errors import SqlglotError

from datalyst.catalog.query_tables.resolving import DEFAULT_SCHEMA, tables_in_sql
from datalyst.core.models import DataSchema

CLICKHOUSE = "clickhouse"
BEFORE = "laginframe"
AFTER = "leadinframe"
ALL_ROWS = "ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING"


def missing_neighbours(
    sql: str,
    schema: DataSchema,
    dialect: str = "postgres",
    default_schema: str = DEFAULT_SCHEMA,
) -> str | None:
    """The first order of a customer has none before it. There lagInFrame gives the year
    1970, unless the column can be NULL, and then a gap between orders is 56 years."""
    if dialect != CLICKHOUSE:
        return None
    try:
        tree = sqlglot.parse_one(sql, read=dialect)
    except (SqlglotError, RecursionError):
        return None
    names = tables_in_sql(sql, schema, dialect, default_schema)
    can_be_null = {
        column.name.lower()
        for table in schema.tables
        if table.qualified_name in names
        for column in table.columns
        if column.nullable
    }
    for window in tree.find_all(exp.Window):
        function = window.this
        name = function.name.lower() if isinstance(function, exp.Anonymous) else ""
        if name not in (BEFORE, AFTER) or not function.expressions:
            continue
        value = function.expressions[0]
        has_own_default = len(function.expressions) > 2
        if not has_own_default and not _can_be_null(value, can_be_null):
            shown = value.sql(dialect=dialect)
            return (
                f"{function.name}({shown}) gives 0 or the year 1970 where there is no "
                f"such row. Write {function.name}(toNullable({shown})), which gives "
                "NULL there."
            )
        if name == AFTER and not _reaches_later_rows(window):
            return (
                f"{function.name} sees no later row in this window. Add {ALL_ROWS} "
                "after its ORDER BY."
            )
    return None


def _can_be_null(value: exp.Expression, can_be_null: set[str]) -> bool:
    if isinstance(value, exp.Anonymous):
        return value.name.lower() == "tonullable"
    return isinstance(value, exp.Column) and value.name.lower() in can_be_null


def _reaches_later_rows(window: exp.Window) -> bool:
    frame = window.args.get("spec")
    select = window.find_ancestor(exp.Select)
    for named in (select.args.get("windows") if select else None) or []:
        if frame is None and window.alias and named.name == window.alias:
            frame = named.args.get("spec")
    return frame is not None and frame.args.get("end_side") == "FOLLOWING"
