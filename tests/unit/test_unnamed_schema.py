"""A table named without its schema is looked for in the database's default schema."""

import pytest

from datalyst.catalog.query_tables import catalog_problems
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
    ("dialect", "default"),
    [("postgres", "public"), ("tsql", "dbo"), ("mysql", "shop"), ("oracle", "APP")],
)
def test_a_table_of_a_chosen_schema_needs_its_name(dialect, default):
    chosen = catalog("sales.staff")
    [problem] = catalog_problems("SELECT id FROM staff", chosen, dialect, default)
    assert problem == 'Write "staff" with its schema: sales.staff.'
    named = "SELECT id FROM sales.staff"
    assert catalog_problems(named, chosen, dialect, default) == []


def test_a_table_of_the_default_schema_needs_none():
    both = catalog("sales.staff", "public.staff", "public.orders")
    query = "WITH staff_ids AS (SELECT id FROM staff) SELECT id FROM staff_ids"
    assert catalog_problems(query, both) == []
    assert catalog_problems("SELECT id FROM Orders", both) == []


def test_a_collection_of_another_database_needs_it():
    [problem] = catalog_problems(
        "db.staff.find({})", catalog("hr.staff"), "mongodb", "shop"
    )
    assert problem.endswith('db.getSiblingDB("hr").staff.')
