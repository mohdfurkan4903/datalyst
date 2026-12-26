from collections.abc import Iterable

from datalyst.catalog.query_tables.references import TableReference, referenced_tables
from datalyst.core.models import DataSchema, Table

DEFAULT_SCHEMA = "public"


def tables_in_sql(
    sql: str,
    schema: DataSchema,
    dialect: str = "postgres",
    default_schema: str = DEFAULT_SCHEMA,
) -> list[str]:
    references = referenced_tables(sql, dialect)
    found, _ = resolve_tables(references, schema, default_schema)
    return found


def resolve_tables(
    references: Iterable[TableReference],
    schema: DataSchema,
    default_schema: str = DEFAULT_SCHEMA,
) -> tuple[list[str], list[str]]:
    """The full names of the tables the catalog has, and the names it doesn't have."""
    full_names = {t.qualified_name.lower(): t.qualified_name for t in schema.tables}
    found, missing = [], []
    for schema_name, name in references:
        written = f"{schema_name}.{name}" if schema_name else name
        if schema_name:
            table = full_names.get(written.lower())
        else:
            known = find_table(name, schema, default_schema)
            table = known.qualified_name if known else None
        if table:
            found.append(table)
        else:
            missing.append(written)
    return list(dict.fromkeys(found)), missing


def in_another_schema(
    references: Iterable[TableReference],
    schema: DataSchema,
    default_schema: str = DEFAULT_SCHEMA,
) -> list[str]:
    """The full names of tables that the query names without their schema, though the
    database would look for them in another one, its default. That one can have a
    table of the same name, which doesn't belong to the source."""
    without_schema = [(None, name) for named, name in references if not named]
    found, _ = resolve_tables(without_schema, schema, default_schema)
    in_default = f"{default_schema}.".lower()
    return [table for table in found if not table.lower().startswith(in_default)]


def find_table(name: str, schema: DataSchema, default_schema: str) -> Table | None:
    """The table meant by a name without its schema; None if it could be several."""
    same_name = [t for t in schema.tables if t.name.lower() == name.lower()]
    for table in same_name:
        if table.schema_name == default_schema:
            return table
    return same_name[0] if len(same_name) == 1 else None
