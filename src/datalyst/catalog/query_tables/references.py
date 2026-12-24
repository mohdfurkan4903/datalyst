import sqlglot
from sqlglot import exp
from sqlglot.errors import SqlglotError

from datalyst.core.exceptions import UnsafeQueryError

MONGODB = "mongodb"

# The schema, when the query names it, and the table.
TableReference = tuple[str | None, str]


def referenced_tables(sql: str, dialect: str = "postgres") -> list[TableReference]:
    """The tables a query reads; none when it can't be parsed."""
    if dialect == MONGODB:
        return _collections_in_query(sql)
    try:
        tree = sqlglot.parse_one(sql, read=dialect)
    except (SqlglotError, RecursionError):
        return []
    named_in_query = {cte.alias_or_name.lower() for cte in tree.find_all(exp.CTE)}
    references: dict[TableReference, None] = {}
    for table in tree.find_all(exp.Table):
        schema = table.db or None
        is_function = not isinstance(table.this, exp.Identifier)
        is_cte = schema is None and table.name.lower() in named_in_query
        if not is_function and not is_cte:
            references.setdefault((schema, table.name))
    return list(references)


def _collections_in_query(query: str) -> list[TableReference]:
    # Imported only for MongoDB, whose driver may not be installed.
    from datalyst.connectors.mongodb import parse_query

    try:
        parsed = parse_query(query)
    except UnsafeQueryError:
        return []
    return [(parsed.database, name) for name in parsed.collections]
