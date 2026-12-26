import difflib
import re

import sqlglot
from sqlglot import exp
from sqlglot.dialects.dialect import Dialect
from sqlglot.errors import OptimizeError, SqlglotError
from sqlglot.optimizer.qualify import qualify

from datalyst.catalog.query_tables.references import MONGODB, referenced_tables
from datalyst.catalog.query_tables.resolving import (
    DEFAULT_SCHEMA,
    in_another_schema,
    resolve_tables,
)
from datalyst.core.models import DataSchema, Table

_UNRESOLVED = re.compile(
    r"(?:Column '?\"?([\w.]+)\"?'? could not be resolved"
    r"|Unknown column: \"?([\w.]+))",
    re.IGNORECASE,
)
# MySQL takes a column in any capitals, which sqlglot doesn't know.
_COMPARING_NAMES = {"mysql": "mysql, normalization_strategy=case_insensitive"}


def catalog_problems(
    sql: str,
    schema: DataSchema,
    dialect: str = "postgres",
    default_schema: str = DEFAULT_SCHEMA,
) -> list[str]:
    """What the query uses that the catalog doesn't have, for the model to correct."""
    references = referenced_tables(sql, dialect)
    found, missing = resolve_tables(references, schema, default_schema)
    if missing:
        return [_missing_table(name, schema) for name in missing]
    if elsewhere := in_another_schema(references, schema, default_schema):
        return [_missing_schema(name, dialect) for name in elsewhere]
    if dialect == MONGODB:  # its connector checks the fields
        return []
    tables = [table for table in schema.tables if table.qualified_name in found]
    column = _unknown_column(sql, tables, dialect, default_schema)
    return [_missing_column(column, tables, dialect)] if column else []


def _missing_table(name: str, schema: DataSchema) -> str:
    known = [table.qualified_name for table in schema.tables]
    hint = _did_you_mean(name.split(".")[-1], known, shown_as=known)
    return f'Table "{name}" does not exist.{hint}'


def _missing_schema(full_name: str, dialect: str) -> str:
    schema, name = full_name.split(".", 1)
    if dialect == MONGODB:
        full_name = f'db.getSiblingDB("{schema}").{name}'
    return f'Write "{name}" with its schema: {full_name}.'


def _missing_column(column: str, tables: list[Table], dialect: str) -> str:
    known = [(table.name, known.name) for table in tables for known in table.columns]
    hint = _did_you_mean(
        column,
        [name for _, name in known],
        shown_as=[f"{table}.{_as_written(name, dialect)}" for table, name in known],
    )
    return f'Column "{column}" does not exist in the tables used.{hint}'


def _as_written(name: str, dialect: str) -> str:
    """The name as a query has to write it: "createdAt" needs its quotes."""
    plain = exp.to_identifier(name)
    known = Dialect.get_or_raise(dialect).normalize_identifier(plain.copy())
    needs_quotes = plain.args.get("quoted") or known.name != name
    return plain.sql(dialect=dialect, identify=bool(needs_quotes))


def _unknown_column(
    sql: str, tables: list[Table], dialect: str, default_schema: str
) -> str | None:
    def quoted(name: str) -> str:
        """In quotes a name keeps its capitals; without them sqlglot changes it."""
        return exp.to_identifier(name, quoted=True).sql(dialect=dialect)

    columns_by_table: dict[str, dict[str, dict[str, str]]] = {}
    for table in tables:
        in_schema = columns_by_table.setdefault(quoted(table.schema_name), {})
        in_schema[quoted(table.name)] = {
            quoted(column.name): "TEXT" for column in table.columns
        }
    default = exp.to_identifier(default_schema, quoted=True) if default_schema else None
    try:
        qualify(
            sqlglot.parse_one(sql, read=dialect),
            schema=columns_by_table,
            dialect=_COMPARING_NAMES.get(dialect, dialect),
            db=default,
            validate_qualify_columns=True,
            quote_identifiers=False,
        )
    except OptimizeError as error:
        if named := _UNRESOLVED.search(str(error)):
            return (named.group(1) or named.group(2)).split(".")[-1]
    except (SqlglotError, RecursionError):
        pass
    return None


def _did_you_mean(name: str, known: list[str], shown_as: list[str]) -> str:
    lowered = [candidate.lower() for candidate in known]
    close = difflib.get_close_matches(name.lower(), lowered, n=3, cutoff=0.5)
    if not close:
        return ""
    hints = dict.fromkeys(shown_as[lowered.index(match)] for match in close)
    return f" Did you mean: {', '.join(hints)}?"
