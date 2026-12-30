"""What a query reads from."""

from sqlglot import exp

from datalyst.catalog.query_tables.resolving import find_table
from datalyst.catalog.query_tables.uniqueness import Source
from datalyst.core.models import DataSchema, Table


def read_sources(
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
