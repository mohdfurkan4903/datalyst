import sqlglot
from sqlglot import exp
from sqlglot.errors import SqlglotError

from datalyst.catalog.query_tables.calculations import (
    calculations,
    values_of,
)
from datalyst.catalog.query_tables.joins import (
    NamedColumn,
    joined_columns,
    named_column,
    repeating_columns,
    with_one_match,
)
from datalyst.catalog.query_tables.named_counts import (
    counts_all,
    table_it_is_named_after,
)
from datalyst.catalog.query_tables.references import MONGODB
from datalyst.catalog.query_tables.resolving import DEFAULT_SCHEMA
from datalyst.catalog.query_tables.sources import read_sources
from datalyst.catalog.query_tables.uniqueness import Source, is_unique
from datalyst.core.models import DataSchema


def repeated_rows(
    sql: str,
    schema: DataSchema,
    dialect: str = "postgres",
    default_schema: str = DEFAULT_SCHEMA,
) -> str | None:
    """Which total, count or average uses the same row several times, because a join
    repeats it: an order joined to its items is there once for each item."""
    if dialect == MONGODB:
        return None
    try:
        tree = sqlglot.parse_one(sql, read=dialect)
    except (SqlglotError, RecursionError):
        return None
    for select in tree.find_all(exp.Select):
        sources = read_sources(select, tree, schema, default_schema)
        joined = joined_columns(select, sources)
        for calculation in calculations(select):
            name = _source_of_values(calculation, sources)
            name = name or table_it_is_named_after(calculation, sources)
            if name is None:
                continue
            repeaters = repeating_columns(name, sources, joined)
            if not repeaters or _is_right_per_group(
                calculation, name, repeaters, select, sources, joined
            ):
                continue
            repeated_by = repeaters[0][0]
            named = calculation.parent if counts_all(calculation) else calculation
            return (
                f"{named.sql(dialect=dialect)} uses rows of {name} several "
                f"times: the join to {repeated_by} repeats each of them once for "
                f"every matching row of {repeated_by}."
            )
    return None


def _source_of_values(
    calculation: exp.AggFunc, sources: dict[str, Source]
) -> str | None:
    """Where the values come from, if from one place. None when only a condition uses
    columns, as in the share of orders from Germany: that counts the joined rows, which
    is right. Counting a column that isn't a key may do the same."""
    names = {column.table.lower() for column in calculation.find_all(exp.Column)}
    values = list(values_of(calculation))
    if len(names) != 1 or not names <= sources.keys() or not values:
        return None
    name = names.pop()
    if isinstance(calculation, exp.Count) and not all(
        is_unique(sources[name], column.name.lower()) for column in values
    ):
        return None
    return name


def _is_right_per_group(
    calculation: exp.AggFunc,
    name: str,
    repeaters: list[NamedColumn],
    select: exp.Select,
    sources: dict[str, Source],
    joined: list[set[NamedColumn]],
) -> bool:
    """With one group for each order, the order and its customer are the same in all rows
    of a group: their averages are right, and counting the order counts the rows joined
    to it. A total is right only if nothing repeats the order."""
    group = select.args.get("group")
    if group is None:
        return False
    fixed = {named_column(column) for column in group.expressions} - {None}
    fixed |= {column for columns in joined if fixed & columns for column in columns}
    for one, column in fixed:
        if one not in sources or not is_unique(sources[one], column):
            continue
        same_in_group = with_one_match(one, sources, joined)
        for columns in joined:
            if same_in_group & {source for source, _ in columns}:
                fixed = fixed | columns
        if isinstance(calculation, exp.Count) and one == name:
            return True
        if name in same_in_group and not repeating_columns(one, sources, joined):
            return True
        if name in same_in_group and isinstance(calculation, exp.Avg):
            return True
    # The payments of an order repeat all of its items equally often.
    return isinstance(calculation, exp.Avg) and fixed.issuperset(repeaters)
