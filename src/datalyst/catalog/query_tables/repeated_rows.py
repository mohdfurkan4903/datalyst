import sqlglot
from sqlglot import exp
from sqlglot.errors import SqlglotError

from datalyst.catalog.query_tables.calculations import (
    calculations,
    in_this_query,
    values_of,
)
from datalyst.catalog.query_tables.references import MONGODB
from datalyst.catalog.query_tables.resolving import DEFAULT_SCHEMA, find_table
from datalyst.core.models import DataSchema, Table

# A table or subquery as the query calls it, and one of its columns.
NamedColumn = tuple[str, str]
Source = Table | exp.Select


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
        sources = _sources(select, tree, schema, default_schema)
        joined = _joined_columns(select, sources)
        for calculation in calculations(select):
            name = _source_of_values(calculation, sources)
            if name is None or _is_right_per_group(calculation, name, select, joined):
                continue
            if repeated_by := _repeated_by(name, sources, joined):
                return (
                    f"{calculation.sql(dialect=dialect)} uses rows of {name} several "
                    f"times: the join to {repeated_by} repeats each of them once for "
                    f"every matching row of {repeated_by}."
                )
    return None


def _sources(
    select: exp.Select, tree: exp.Expression, schema: DataSchema, default_schema: str
) -> dict[str, Source]:
    """What the query reads from, by the name it uses for it."""
    named = {cte.alias.lower(): cte.this for cte in tree.find_all(exp.CTE)}
    start = select.args.get("from_")
    read = [start.this] if start else []
    read += [join.this for join in select.args.get("joins") or []]
    sources: dict[str, Source] = {}
    for part in read:
        if isinstance(part, exp.Subquery):
            source = part.this
        elif part.name.lower() in named and not part.args.get("db"):
            source = named[part.name.lower()]
        else:
            source = _table(part, schema, default_schema)
        if isinstance(source, Table | exp.Select):
            sources[part.alias_or_name.lower()] = source
    return sources


def _table(
    part: exp.Expression, schema: DataSchema, default_schema: str
) -> Table | None:
    if not isinstance(part, exp.Table):
        return None
    if not part.db:
        return find_table(part.name, schema, default_schema)
    full_name = f"{part.db}.{part.name}".lower()
    same = (t for t in schema.tables if t.qualified_name.lower() == full_name)
    return next(same, None)


def _joined_columns(
    select: exp.Select, sources: dict[str, Source]
) -> list[set[NamedColumn]]:
    """The columns that are equal to each other in every row, as one set each."""
    conditions = [join.args.get("on") for join in select.args.get("joins") or []]
    conditions.append(select.args.get("where"))
    groups: list[set[NamedColumn]] = []
    for condition in filter(None, conditions):
        for equal in in_this_query(condition, exp.EQ):
            pair = {_named(side) for side in (equal.left, equal.right)}
            if None in pair or any(name not in sources for name, _ in pair):
                continue
            for group in [group for group in groups if group & pair]:
                groups.remove(group)
                pair |= group
            groups.append(pair)
    return groups


def _named(column: exp.Expression) -> NamedColumn | None:
    if not isinstance(column, exp.Column) or not column.table:
        return None
    return column.table.lower(), column.name.lower()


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
        _is_unique(sources[name], column.name.lower()) for column in values
    ):
        return None
    return name


def _is_right_per_group(
    calculation: exp.AggFunc,
    name: str,
    select: exp.Select,
    joined: list[set[NamedColumn]],
) -> bool:
    """With one group for each row, its average is right, and counting it counts the
    rows that were joined to it. Only a total is still too high."""
    if isinstance(calculation, exp.Sum):
        return False
    group = select.args.get("group")
    grouped = {_named(column) for column in group.expressions} if group else set()
    return any(
        grouped & columns and name in {source for source, _ in columns}
        for columns in joined
    )


def _repeated_by(
    name: str, sources: dict[str, Source], joined: list[set[NamedColumn]]
) -> str | None:
    for columns in joined:
        if any(
            source == name and _is_unique(sources[source], column)
            for source, column in columns
        ):
            for source, column in sorted(columns):
                if source != name and _has_many(sources[source], column):
                    return source
    return None


def _is_unique(source: Source, column: str) -> bool:
    if isinstance(source, exp.Select):
        return _is_grouped_by(source, column)
    known = next((c for c in source.columns if c.name.lower() == column), None)
    if known is None:
        return False
    only_key = [key.lower() for key in source.primary_key] == [column]
    return only_key or bool(known.profile and known.profile.unique)


def _is_grouped_by(select: exp.Select, column: str) -> bool:
    """Whether the subquery has one row for each value of the column."""
    group = select.args.get("group")
    if group is None or len(group.expressions) != 1:
        return False
    key = group.expressions[0]
    for position, shown in enumerate(select.expressions, start=1):
        if shown.alias_or_name.lower() == column:
            return key.name.lower() in {str(position), column, shown.unalias().name}
    return False


def _has_many(source: Source, column: str) -> bool:
    """Whether several rows can have the same value, as the items of an order have."""
    if isinstance(source, exp.Select):
        return False
    links = {key.column.lower() for key in source.foreign_keys}
    return column in links and not _is_unique(source, column)
