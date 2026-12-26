from sqlglot import exp

from datalyst.catalog.query_tables.references import MONGODB, find_tables
from datalyst.catalog.query_tables.resolving import DEFAULT_SCHEMA, find_table
from datalyst.core.models import DataSchema

# Uploaded files and SQLite have a single schema, so its name would only be noise.
ONE_SCHEMA = frozenset({"duckdb", "sqlite"})


def complete_table_names(
    sql: str,
    schema: DataSchema,
    dialect: str = "postgres",
    default_schema: str = DEFAULT_SCHEMA,
) -> str:
    """The query with the schema before each table that is named without one. The
    database would look for it in the schemas of its login, and could read a table of
    the same name that doesn't belong to the source."""
    if dialect == MONGODB or dialect in ONE_SCHEMA:
        return sql
    added: dict[int, str] = {}
    for table in find_tables(sql, dialect):
        known = None if table.db else find_table(table.name, schema, default_schema)
        place = table.this.meta.get("start")
        if known is not None and place is not None:
            name = exp.to_identifier(known.schema_name, quoted=True)
            added[place] = f"{name.sql(dialect=dialect)}."
    for place in sorted(added, reverse=True):
        sql = sql[:place] + added[place] + sql[place:]
    return sql
