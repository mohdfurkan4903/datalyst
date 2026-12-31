"""Finds groups that are split by something the result doesn't show: the same month or
country is then in several rows, each with a part of its total."""

from collections.abc import Iterator

import sqlglot
from sqlglot import exp
from sqlglot.errors import SqlglotError

from datalyst.catalog.query_tables.calculations import calculations
from datalyst.catalog.query_tables.joins import (
    NamedColumn,
    joined_columns,
    named_column,
)
from datalyst.catalog.query_tables.references import MONGODB
from datalyst.catalog.query_tables.resolving import DEFAULT_SCHEMA
from datalyst.catalog.query_tables.sources import read_sources
from datalyst.catalog.query_tables.uniqueness import Source, is_unique
from datalyst.core.models import DataSchema

PERIODS = (
    exp.TimeToStr,
    exp.ToChar,
    exp.TimestampTrunc,
    exp.DateTrunc,
    exp.Extract,
    exp.Year,
    exp.Quarter,
    exp.Month,
)


def split_groups(
    sql: str,
    schema: DataSchema,
    dialect: str = "postgres",
    default_schema: str = DEFAULT_SCHEMA,
) -> str | None:
    if dialect == MONGODB:
        return None
    try:
        tree = sqlglot.parse_one(sql, read=dialect)
    except (SqlglotError, RecursionError):
        return None
    for select in tree.find_all(exp.Select):
        if not select.args.get("group") or not select.find(exp.AggFunc):
            continue
        sources = read_sources(select, tree, schema, default_schema)
        keys = [_with_source(key, sources) for key in _group_keys(select)]
        if any(key and is_unique(sources[key[0]], key[1]) for key in keys):
            continue  # One group for each order: nothing is split.
        for source, column in filter(None, keys):
            if period := _shown_period(select, column, sources[source]):
                shown = period.sql(dialect=dialect)
                return (
                    f"GROUP BY {column} makes one row for every exact time, but the "
                    f"result only shows {shown}, so the same one is in several rows. "
                    f"Group by {shown} instead."
                )
        for key in _split_by_a_total(select, keys, sources):
            return (
                f"GROUP BY {'.'.join(key)} makes one row for every different "
                f"{key[1]}, so the other columns of GROUP BY repeat, each with a part "
                f"of its total. Take {key[1]} out of GROUP BY and add it up with SUM."
            )
    return None


def _group_keys(select: exp.Select) -> Iterator[exp.Expression]:
    """What it is grouped by, also where that is only a position or a new name."""
    named = {shown.alias.lower(): shown for shown in select.expressions if shown.alias}
    for key in select.args["group"].expressions:
        if isinstance(key, exp.Literal) and key.name.isdigit():
            position = int(key.name) - 1
            if position < len(select.expressions):
                yield select.expressions[position].unalias()
        elif isinstance(key, exp.Column) and not key.table:
            yield named.get(key.name.lower(), key).unalias()
        else:
            yield key


def _with_source(key: exp.Expression, sources: dict[str, Source]) -> NamedColumn | None:
    if isinstance(key, exp.Column) and not key.table and len(sources) == 1:
        return next(iter(sources)), key.name.lower()
    named = named_column(key)
    return named if named and named[0] in sources else None


def _shown_period(
    select: exp.Select, column: str, source: Source
) -> exp.Expression | None:
    """The month or year of the column, if the result doesn't show the column itself."""
    if isinstance(source, exp.Select):
        made_of = _shown_as(source, column)
        if made_of is None or made_of.find(*PERIODS, exp.Cast, exp.Anonymous):
            return None  # It may be a month already.
    found = None
    for shown in select.expressions:
        value = shown.unalias()
        columns = {each.name.lower() for each in value.find_all(exp.Column)}
        if column not in columns or value.find(exp.AggFunc):
            continue
        if not isinstance(value, PERIODS) or "%d" in value.sql():
            return None
        found = found or value
    return found


def _split_by_a_total(
    select: exp.Select, keys: list[NamedColumn | None], sources: dict[str, Source]
) -> Iterator[NamedColumn]:
    """Totals of a subquery that has several rows for one group. How many customers have
    each number of orders is right: it counts, and adds nothing up."""
    if len(keys) < 2 or all(isinstance(c, exp.Count) for c in calculations(select)):
        return
    fixed = {key for key in keys if key}
    for columns in joined_columns(select, sources):
        if fixed & columns:
            fixed |= columns
    for name, column in filter(None, keys):
        source = sources[name]
        if not isinstance(source, exp.Select) or not source.args.get("group"):
            continue
        total = _shown_as(source, column)
        if total is None or not total.find(exp.AggFunc) or total.find(exp.Window):
            continue
        rows_of = [
            (name, shown.alias_or_name.lower())
            for shown in source.expressions
            if not shown.find(exp.AggFunc)
        ]
        if rows_of and not fixed.issuperset(rows_of):
            yield name, column


def _shown_as(source: exp.Select, column: str) -> exp.Expression | None:
    for shown in source.expressions:
        if shown.alias_or_name.lower() == column:
            return shown.unalias()
    return None
