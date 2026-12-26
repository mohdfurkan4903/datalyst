import sqlglot
from sqlglot import exp
from sqlglot.dialects.dialect import Dialect
from sqlglot.errors import SqlglotError

from datalyst.core.exceptions import UnsafeQueryError

MONGODB = "mongodb"
# Here a WITH can read itself without the word RECURSIVE.
ALWAYS_RECURSIVE = frozenset({"tsql", "oracle", "sqlite"})
# Here FROM dual stands for no table at all.
HAS_DUAL = frozenset({"oracle", "mysql"})

# The schema, when the query names it, and the table.
TableReference = tuple[str | None, str]


def referenced_tables(sql: str, dialect: str = "postgres") -> list[TableReference]:
    """The tables a query reads; none when it can't be parsed."""
    if dialect == MONGODB:
        return _collections_in_query(sql)
    tables = find_tables(sql, dialect)
    return list(dict.fromkeys((table.db or None, table.name) for table in tables))


def find_tables(sql: str, dialect: str) -> list[exp.Table]:
    """Each place where the query reads a table of the database."""
    try:
        tree = sqlglot.parse_one(sql, read=dialect)
    except (SqlglotError, RecursionError):
        return []
    return [
        table
        for table in tree.find_all(exp.Table)
        if isinstance(table.this, exp.Identifier)  # not a function
        and (table.db or not _is_named_in_query(table, dialect))
        and not _is_dual(table, dialect)
    ]


def _is_dual(table: exp.Table, dialect: str) -> bool:
    return dialect in HAS_DUAL and not table.db and table.name.lower() == "dual"


def _is_named_in_query(table: exp.Table, dialect: str) -> bool:
    """Whether it is a WITH of the query. In WITH a AS (SELECT * FROM a), the inner a
    is a table, unless the WITH may read itself."""
    name = _normalized(table.this, dialect)
    came_from: exp.Expression = table
    node = table.parent
    while node is not None:
        if isinstance(node, exp.With):
            reads_itself = node.recursive or dialect in ALWAYS_RECURSIVE
            place = node.expressions.index(came_from)
            visible = node.expressions[: place + 1 if reads_itself else place]
        else:
            named = node.args.get("with_")
            is_inside = named is None or named is came_from
            visible = [] if is_inside else named.expressions
        if any(_normalized(cte.args["alias"].this, dialect) == name for cte in visible):
            return True
        came_from, node = node, node.parent
    return False


def _normalized(name: exp.Expression, dialect: str) -> str:
    """As the database compares names: PostgreSQL reads Staff as staff."""
    return Dialect.get_or_raise(dialect).normalize_identifier(name.copy()).name


def _collections_in_query(query: str) -> list[TableReference]:
    # Imported only for MongoDB, whose driver may not be installed.
    from datalyst.connectors.mongodb import parse_query

    try:
        parsed = parse_query(query)
    except UnsafeQueryError:
        return []
    return [(parsed.database, name) for name in parsed.collections]
