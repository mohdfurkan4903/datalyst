from sqlglot import exp

from datalyst.core.models import Table

# What a query reads from: a table of the database, or a query of its own.
Source = Table | exp.Select


def is_unique(source: Source, column: str) -> bool:
    """Whether each value of the column is there once, as in a key."""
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


def has_many(source: Source, column: str) -> bool:
    """Whether several rows can have the same value, as the items of an order have."""
    if isinstance(source, exp.Select):
        return False
    links = {key.column.lower() for key in source.foreign_keys}
    return column in links and not is_unique(source, column)
