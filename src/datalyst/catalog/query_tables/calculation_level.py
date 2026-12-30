"""Finds figures that are calculated at another level than they are named after: an
average of single items instead of orders, or one count for each customer."""

import re
from collections.abc import Iterator

import sqlglot
from sqlglot import exp
from sqlglot.errors import SqlglotError

from datalyst.catalog.query_tables.calculations import in_this_query, values_of
from datalyst.catalog.query_tables.joins import named_column
from datalyst.catalog.query_tables.named_counts import singular_words
from datalyst.catalog.query_tables.references import MONGODB
from datalyst.catalog.query_tables.resolving import DEFAULT_SCHEMA
from datalyst.catalog.query_tables.sources import read_sources
from datalyst.catalog.query_tables.uniqueness import Source
from datalyst.core.models import DataSchema, Table

AVERAGES = (exp.Avg, exp.Median, exp.PercentileCont, exp.PercentileDisc)


def wrong_level(
    sql: str,
    question: str,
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
    if isinstance(tree, exp.Select) and (keys := _groups_not_shown(tree)):
        shown = ", ".join(column.sql(dialect=dialect) for column in tree.expressions)
        return (
            f"It returns {shown} once for every {keys}, as a list that doesn't say "
            f"which {keys} each row is about."
        )
    for select in tree.find_all(exp.Select):
        sources = read_sources(select, tree, schema, default_schema)
        for figure, parts in _figures(select, sources):
            whole = _named_whole(figure, parts, question, schema)
            if whole and not _is_grouped_by(select, parts, whole, sources):
                return (
                    f"{figure.sql(dialect=dialect)} is calculated from single rows of "
                    f"{parts.name}, not of {whole.name}: one row of {whole.name} "
                    f"can have several rows of {parts.name}."
                )
    return None


def _groups_not_shown(select: exp.Select) -> str:
    """What the rows are grouped by, if they show only calculations. The first of a
    sorted list needs no name, as in the highest number of orders of a customer."""
    group = select.args.get("group")
    if group is None or not group.expressions:
        return ""
    if any(select.args.get(part) for part in ("limit", "fetch", "distinct", "order")):
        return ""
    if any(isinstance(shown.unalias(), exp.Star) for shown in select.expressions):
        return ""
    keys = {key.sql() for key in group.expressions}
    for shown in select.expressions:
        calculated = shown.find(exp.AggFunc)
        if not calculated or shown.find(exp.Window):
            return ""
        outside = [
            column
            for column in shown.find_all(exp.Column)
            if not column.find_ancestor(exp.AggFunc)
        ]
        if outside or (
            isinstance(calculated, exp.Min | exp.Max) and calculated.this.sql() in keys
        ):
            return ""
    return ", ".join(key.name or key.sql() for key in group.expressions)


def _figures(
    select: exp.Select, sources: dict[str, Source]
) -> Iterator[tuple[exp.Expression, Table]]:
    """AVG(quantity), SUM(quantity) / COUNT(*) and the like, with the table of the
    values. Other figures, such as SUM(quantity), are the same at every level."""
    for shown in select.expressions:
        for figure in in_this_query(shown, *AVERAGES, exp.Div, exp.Max, exp.Min):
            values = _averaged(figure)
            if values is None:
                continue
            tables = {column.table.lower() for column in values_of(values)}
            if tables == {""} and len(sources) == 1:
                tables = set(sources)
            source = sources.get(tables.pop()) if len(tables) == 1 else None
            if isinstance(source, Table):
                yield shown, source


def _averaged(figure: exp.Expression) -> exp.Expression | None:
    """What it is calculated from, if that depends on the level."""
    if isinstance(figure, exp.Div):
        total, count = figure.left.find(exp.Sum), figure.right.find(exp.Count)
        counts_rows = count and not count.find(exp.Distinct, exp.Column)
        return total if counts_rows else None
    if isinstance(figure, exp.PercentileCont | exp.PercentileDisc):
        return figure.parent if isinstance(figure.parent, exp.WithinGroup) else figure
    # The highest amount, not the latest date.
    if isinstance(figure, exp.Max | exp.Min) and not figure.find(exp.Mul):
        return None
    return figure


def _named_whole(
    figure: exp.Expression, parts: Table, question: str, schema: DataSchema
) -> Table | None:
    """The table whose rows consist of these parts, if the figure is named after it:
    "average order value" and "units per order" are about orders, not about items."""
    said = singular_words(figure.alias)
    asked = re.sub(r"[^a-z ]", " ", question.lower())
    if singular_words(parts.name) <= said:
        return None
    # The average order value per customer country is about orders.
    parts_asked = singular_words(parts.name) <= singular_words(asked)
    for key in parts.foreign_keys:
        for table in schema.tables:
            words = singular_words(table.name)
            if not words or not _is_named(key.references_table, table):
                continue
            per_whole = f" per {' '.join(sorted(words))} " in f"{asked} "
            if words <= said or (per_whole and not parts_asked):
                return table
    return None


def _is_named(name: str, table: Table) -> bool:
    return name.lower() in {table.name.lower(), table.qualified_name.lower()}


def _is_grouped_by(
    select: exp.Select, parts: Table, whole: Table, sources: dict[str, Source]
) -> bool:
    """Whether each group has the parts of one row, as in the average price of the
    items of each order."""
    group = select.args.get("group")
    links = {
        key.column.lower()
        for key in parts.foreign_keys
        if _is_named(key.references_table, whole)
    }
    for column in group.expressions if group else []:
        name, key = named_column(column) or ("", column.name.lower())
        source = sources.get(name)
        if key in links and source in (parts, None):
            return True
        if source is whole and key in {each.lower() for each in whole.primary_key}:
            return True
    return False
