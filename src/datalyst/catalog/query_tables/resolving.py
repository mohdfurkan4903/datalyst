from collections import defaultdict
from collections.abc import Iterable

from datalyst.catalog.query_tables.references import TableReference, referenced_tables
from datalyst.core.models import DataSchema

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
    same_name: dict[str, list[str]] = defaultdict(list)
    for table in schema.tables:
        same_name[table.name.lower()].append(table.qualified_name)
    found, missing = [], []
    for schema_name, name in references:
        written = f"{schema_name}.{name}" if schema_name else name
        if schema_name:
            table = full_names.get(written.lower())
        else:
            table = _choose(same_name.get(name.lower(), []), default_schema)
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


def _choose(tables: list[str], default_schema: str) -> str | None:
    """The table meant by a name without its schema; None if it could be several."""
    for table in tables:
        if table.startswith(f"{default_schema}."):
            return table
    return tables[0] if len(tables) == 1 else None
