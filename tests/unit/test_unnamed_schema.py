"""A table named without its schema is looked for in the database's default schema."""

import pytest

from datalyst.catalog.query_tables import (
    catalog_problems,
    complete_table_names,
    referenced_tables,
)
from datalyst.core.models import Column, DataSchema, Table


def catalog(*names):
    columns = [Column(name="id", data_type="integer")]
    tables = [name.split(".") for name in names]
    return DataSchema(
        tables=[
            Table(schema_name=schema, name=name, columns=columns)
            for schema, name in tables
        ]
    )


@pytest.mark.parametrize(
    ("dialect", "default", "completed"),
    [
        ("postgres", "public", '"sales".staff'),
        ("tsql", "dbo", "[sales].staff"),
        ("mysql", "shop", "`sales`.staff"),
        ("clickhouse", "default", '"sales".staff'),
        ("oracle", "APP", '"sales".staff'),
    ],
)
def test_the_schema_of_the_source_is_put_before_a_table(dialect, default, completed):
    known = (catalog("sales.staff"), dialect, default)
    query = "SELECT id FROM {0} WHERE id IN (SELECT id FROM {0})"
    written = complete_table_names(query.format("staff"), *known)
    assert written == query.format(completed)
    assert catalog_problems(written, *known) == []
    assert complete_table_names(written, *known) == written


def test_the_default_schema_is_named_too():
    """The login can have another one, where the same name is another table."""
    both = catalog("sales.staff", "public.staff")
    query = 'SELECT s.id /* é 😀 */ FROM "staff" AS s'
    completed = 'SELECT s.id /* é 😀 */ FROM "public"."staff" AS s'
    assert complete_table_names(query, both) == completed


def test_a_name_in_several_schemas_is_not_guessed():
    several = catalog("sales.staff", "hr.staff")
    query = "SELECT id FROM staff"
    assert complete_table_names(query, several) == query
    [problem] = catalog_problems(query, several)
    assert "sales.staff" in problem and "hr.staff" in problem


@pytest.mark.parametrize("dialect", ["duckdb", "sqlite"])
def test_files_have_no_schema_to_name(dialect):
    query = "SELECT id FROM staff"
    assert complete_table_names(query, catalog("main.staff"), dialect, "main") == query


@pytest.mark.parametrize(
    ("query", "tables"),
    [
        ("WITH a AS (SELECT 1 AS id) SELECT id FROM a", []),
        ("WITH a AS (SELECT 1 AS id) SELECT id FROM A", []),
        ('WITH a AS (SELECT 1 AS id) SELECT id FROM "A"', ["A"]),
        ("WITH a AS (SELECT * FROM a) SELECT id FROM a", ["a"]),
        ("WITH a AS (SELECT * FROM b), b AS (SELECT 1) SELECT * FROM a, b", ["b"]),
        ("WITH b AS (SELECT 1), a AS (SELECT * FROM b) SELECT * FROM a", []),
        ("SELECT * FROM a, (WITH a AS (SELECT 1) SELECT * FROM a) AS x", ["a"]),
        ("WITH a AS (SELECT 1) SELECT * FROM (SELECT * FROM a) AS x", []),
        (
            "WITH RECURSIVE a AS (SELECT 1 UNION SELECT 2 FROM a) SELECT * FROM a",
            [],
        ),
        ("WITH a AS (SELECT 1) SELECT * FROM a UNION SELECT * FROM a", []),
    ],
)
def test_a_with_is_no_table_only_where_it_can_be_read(query, tables):
    assert [name for _, name in referenced_tables(query)] == tables


def test_a_with_of_sql_server_can_read_itself():
    query = "WITH a AS (SELECT 1 AS n UNION ALL SELECT n + 1 FROM a) SELECT n FROM a"
    assert referenced_tables(query, "tsql") == []


def test_a_collection_of_another_database_needs_it():
    [problem] = catalog_problems(
        "db.staff.find({})", catalog("hr.staff"), "mongodb", "shop"
    )
    assert problem.endswith('db.getSiblingDB("hr").staff.')
