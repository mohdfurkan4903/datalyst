"""How the tables and subqueries of a query are joined, and which rows that repeats."""

from sqlglot import exp

from datalyst.catalog.query_tables.calculations import in_this_query
from datalyst.catalog.query_tables.uniqueness import Source, has_many, is_unique

# A table or subquery as the query calls it, and one of its columns.
NamedColumn = tuple[str, str]


def joined_columns(
    select: exp.Select, sources: dict[str, Source]
) -> list[set[NamedColumn]]:
    """The columns that are equal to each other in every row, as one set each."""
    conditions = [join.args.get("on") for join in select.args.get("joins") or []]
    conditions.append(select.args.get("where"))
    groups: list[set[NamedColumn]] = []
    for condition in filter(None, conditions):
        for equal in in_this_query(condition, exp.EQ):
            pair = {named_column(side) for side in (equal.left, equal.right)}
            if None in pair or any(name not in sources for name, _ in pair):
                continue
            for group in [group for group in groups if group & pair]:
                groups.remove(group)
                pair |= group
            groups.append(pair)
    return groups


def named_column(column: exp.Expression) -> NamedColumn | None:
    if not isinstance(column, exp.Column) or not column.table:
        return None
    return column.table.lower(), column.name.lower()


def with_one_match(
    name: str, sources: dict[str, Source], joined: list[set[NamedColumn]]
) -> set[str]:
    """The source itself, and those with at most one row for each of its rows. An item
    has one order, and through it one customer, but the order can have several payments."""
    single = {name}
    while more := {
        source
        for columns in joined
        if single & {source for source, _ in columns}
        for source, column in columns
        if source not in single and is_unique(sources[source], column)
    }:
        single |= more
    return single


def repeating_columns(
    name: str, sources: dict[str, Source], joined: list[set[NamedColumn]]
) -> list[NamedColumn]:
    """The columns that join sources with several matches for one of these rows."""
    single = with_one_match(name, sources, joined)
    repeating = []
    for source in sorted(sources.keys() - single):
        links = [
            column
            for columns in joined
            if single & {other for other, _ in columns}
            for other, column in columns
            if other == source
        ]
        # Joined by two columns, such as order and product, it may match only once.
        if len(links) == 1 and has_many(sources[source], links[0]):
            repeating.append((source, links[0]))
    return repeating
