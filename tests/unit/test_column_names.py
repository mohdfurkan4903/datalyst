"""Column names with capitals, as each database compares them."""

import pytest

from datalyst.catalog.query_tables import catalog_problems
from datalyst.core.models import Column, DataSchema, Table


def problems(query, dialect, schema, table, *columns):
    known = [Column(name=name, data_type="text") for name in columns]
    tables = [Table(schema_name=schema, name=table, columns=known)]
    return catalog_problems(query, DataSchema(tables=tables), dialect, schema)


@pytest.mark.parametrize(
    ("dialect", "schema", "table", "query"),
    [
        ("postgres", "public", "shifts", 'SELECT "createdAt", ID FROM public.shifts'),
        ("postgres", "public", "shifts", 'SELECT s."createdAt" FROM shifts AS s'),
        ("postgres", "Shop", "Shifts", 'SELECT "createdAt" FROM "Shop"."Shifts"'),
        ("oracle", "APP", "SHIFTS", 'SELECT "createdAt", "id" FROM shifts'),
        ("mysql", "shop", "shifts", "SELECT CREATEDAT, Id FROM shop.shifts"),
        ("tsql", "dbo", "Shifts", "SELECT CREATEDAT, [id] FROM dbo.shifts"),
        ("duckdb", "main", "shifts", "SELECT CREATEDAT, id FROM shifts"),
        ("sqlite", "main", "Shifts", "SELECT createdat, id FROM shifts"),
        ("clickhouse", "shop", "shifts", "SELECT createdAt, id FROM shop.shifts"),
        (
            "postgres",
            "public",
            "shifts",
            'WITH a AS (SELECT "createdAt" AS "Day" FROM shifts) SELECT "Day" FROM a',
        ),
    ],
)
def test_a_column_the_database_finds_is_accepted(dialect, schema, table, query):
    assert problems(query, dialect, schema, table, "createdAt", "id") == []


@pytest.mark.parametrize("dialect", ["postgres", "clickhouse"])
def test_a_column_the_database_would_not_find_is_named_as_it_is_written(dialect):
    query = "SELECT createdat FROM public.shifts"
    [problem] = problems(query, dialect, "public", "shifts", "createdAt")
    written = '"createdAt"' if dialect == "postgres" else "createdAt"
    assert problem.endswith(f"Did you mean: shifts.{written}?")


@pytest.mark.parametrize(
    ("dialect", "schema", "column"),
    [("postgres", "public", "total"), ("oracle", "APP", "TOTAL"), ("mysql", "a", "t")],
)
def test_a_column_that_is_not_there_is_refused(dialect, schema, column):
    query = f"SELECT totl_x FROM {schema}.SHIFTS"
    [problem] = problems(query, dialect, schema, "SHIFTS", column, "id")
    assert problem.lower().startswith('column "totl_x" does not exist')
