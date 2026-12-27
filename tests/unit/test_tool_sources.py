"""Finding a source and its tables, and what is said when a query isn't one."""

import logging
from types import SimpleNamespace

import pytest
from mcp.server.mcpserver.exceptions import ToolError

from datalyst.agent.steps.querying import NO_QUERY, QueryRunner
from datalyst.connectors.postgres.validator import PostgresQueryValidator
from datalyst.core.exceptions import UnsafeQueryError
from datalyst.core.models import Column, Role, Table
from datalyst.mcp_server.source_access import find_source, usable_sources
from datalyst.mcp_server.table_description import mentions
from tests.unit.fakes import FakeDataSource


def backend_with(*sources):
    listed = [SimpleNamespace(id=id_, name=name) for id_, name in sources]
    metastore = SimpleNamespace(sources=SimpleNamespace(all=lambda: listed))
    return SimpleNamespace(metastore=metastore)


def person(role=Role.ADMIN):
    is_admin = role == Role.ADMIN
    return SimpleNamespace(is_admin=is_admin, can_use=lambda _: is_admin)


@pytest.mark.parametrize(("said", "found"), [("2", 7), ("7", 7), ("3", 3)])
def test_a_name_that_is_a_number_comes_before_an_id(said, found):
    backend = backend_with((2, "shop"), (7, "2"), (3, "stock"))
    assert find_source(backend, person(), said).id == found


def test_an_admin_without_sources_is_not_sent_to_an_admin():
    backend = backend_with()
    assert usable_sources(backend, person()) == []
    with pytest.raises(ToolError, match="Add one in Datalyst"):
        find_source(backend, person(), None)
    with pytest.raises(ToolError, match="ask a Datalyst admin"):
        find_source(backend, person(Role.ANALYST), None)


def test_words_of_a_search_can_be_apart():
    email = Column(name="email", data_type="text")
    table = Table(schema_name="public", name="customers", columns=[email])
    assert mentions(table, ["customer", "email"])
    assert not mentions(table, ["customer", "phone"])


@pytest.mark.parametrize("query", ["EXPLAIN SELECT 1", "SHOW tables"])
def test_a_refused_statement_is_called_by_its_name(query):
    with pytest.raises(UnsafeQueryError, match=f"got {query.split()[0]}"):
        PostgresQueryValidator().validate(query)


@pytest.mark.parametrize(
    ("query", "told", "logged"),
    [
        ("  ", NO_QUERY, "without a query"),
        ("DROP TABLE orders", "Only SELECT", "was refused"),
    ],
)
def test_an_unusable_answer_of_the_model_is_logged(caplog, query, told, logged):
    caplog.set_level(logging.WARNING, logger="datalyst.agent")
    answer = QueryRunner(FakeDataSource(), max_attempts=3).validate(
        {"query": query, "catalog": None}
    )
    assert told in answer["error"] and logged in caplog.text
