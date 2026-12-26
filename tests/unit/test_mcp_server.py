"""The MCP tools in-process, with fake services: the stdio path, where the
token is checked on every call rather than by the HTTP endpoint."""

from dataclasses import dataclass, field

import anyio
import pytest
from mcp import Client
from mcp.server.mcpserver.exceptions import ToolError

from datalyst.config import Settings
from datalyst.core.exceptions import (
    AuthenticationError,
    LLMRateLimitedError,
    UnsafeQueryError,
)
from datalyst.core.models import (
    AnalysisResult,
    Column,
    DataSchema,
    DataSourceInfo,
    ForeignKey,
    LLMDataPolicy,
    QueryResult,
    Role,
    RoutedAnswer,
    SourceChoice,
    SourceSuggestion,
    Table,
    User,
)
from datalyst.mcp_server.http_endpoint import bearer_token
from datalyst.mcp_server.result_rows import describe_rows
from datalyst.mcp_server.server import build_mcp_server
from datalyst.mcp_server.source_access import find_source
from datalyst.mcp_server.source_description import describe_source_state
from datalyst.mcp_server.table_description import describe_table
from datalyst.security import Principal

ANALYST = User(id=2, email="ann@example.com", role=Role.ANALYST)


def table(name="orders"):
    return Table(
        schema_name="public",
        name=name,
        description="One row per order",
        primary_key=["id"],
        foreign_keys=[
            ForeignKey(
                column="customer_id",
                references_table="public.customers",
                references_column="id",
            )
        ],
        columns=[
            Column(name="id", data_type="integer"),
            Column(
                name="customer_id",
                data_type="integer",
                description="Who ordered",
                sample_values=["7", "9"],
            ),
        ],
    )


@dataclass
class Sources:
    items: list[DataSourceInfo]

    def all(self):
        return self.items


@dataclass
class Metastore:
    sources: Sources


@dataclass
class Config:
    settings: Settings

    def current(self):
        return self.settings


@dataclass
class Auth:
    tokens: dict[str, Principal]
    checks: int = 0

    def authenticate_access_token(self, secret):
        self.checks += 1
        if secret not in self.tokens:
            raise AuthenticationError("Invalid access token.")
        return self.tokens[secret]


@dataclass
class Questions:
    asked: list = field(default_factory=list)
    failure: Exception | None = None
    suggestion: SourceSuggestion | None = None

    def schema(self, principal, source_id):
        principal.require_source(source_id)
        return DataSchema(tables=[table("orders"), table("customers")])

    def ask(self, principal, source_id, question, conversation_id=None):
        principal.require_source(source_id)
        if self.failure:
            raise self.failure
        self.asked.append((principal.user.id, source_id, question))
        return AnalysisResult(
            id=11,
            question=question,
            query="SELECT 1 AS one",
            result=QueryResult(columns=["one"], rows=[[1]], row_count=1),
            trace_id="a" * 32,
            conversation_id=5,
        )

    def ask_anywhere(self, principal, question, source_id=None, conversation_id=None):
        if source_id is None and self.suggestion:
            return self.suggestion
        source_id = source_id or 1
        return RoutedAnswer(
            source=SourceChoice(id=source_id, name="shop", kind="postgresql"),
            answer=self.ask(principal, source_id, question, conversation_id),
        )

    def run_sql(self, principal, source_id, sql):
        principal.require_source(source_id)
        if "delete" in sql.lower():
            raise UnsafeQueryError("Only read-only SELECT queries are allowed.")
        return QueryResult(columns=["n"], rows=[[n] for n in range(10)], row_count=10)


@dataclass
class Backend:
    metastore: Metastore
    config: Config
    auth: Auth
    questions: Questions


@pytest.fixture
def backend():
    shop = DataSourceInfo(id=1, name="shop", kind="postgresql")
    private = DataSourceInfo(id=2, name="finance", kind="postgresql")
    return Backend(
        Metastore(Sources([shop, private])),
        Config(Settings(mcp_max_rows=4)),
        Auth({"dlst_good": Principal(user=ANALYST, sources=frozenset({1}))}),
        Questions(),
    )


def stdio_like(backend, secret):
    """The server as `datalyst mcp` builds it: the token is checked per call."""
    return build_mcp_server(
        lambda: backend,
        lambda _ctx: backend.auth.authenticate_access_token(secret),
    )


def call(server, tool, **arguments):
    async def run():
        async with Client(server) as client:
            return await client.call_tool(tool, arguments)

    result = anyio.run(run)
    if result.is_error:
        return None, result.content[0].text
    return result.structured_content, None


def test_tools_act_for_the_token_owner_with_their_access(backend):
    server = stdio_like(backend, "dlst_good")
    listed, _ = call(server, "list_sources")
    assert [s["name"] for s in listed["sources"]] == ["shop"]

    answer, error = call(server, "ask", question="How many?")
    assert error is None
    assert answer["status"] == "success"
    assert answer["rows"] == [[1]]
    assert backend.questions.asked == [(2, 1, "How many?")]

    _, error = call(server, "ask", question="How many?", source="finance")
    assert 'No data source "finance"' in error
    assert "finance (id" not in error


def test_an_unclear_source_is_offered_to_the_user_and_nothing_runs(backend):
    backend.auth.tokens["dlst_good"] = Principal(
        user=ANALYST, sources=frozenset({1, 2})
    )
    server = stdio_like(backend, "dlst_good")
    shop = SourceChoice(id=1, name="shop", kind="postgresql")
    finance = SourceChoice(id=2, name="finance", kind="postgresql")
    backend.questions.suggestion = SourceSuggestion(
        question="Total?", source=finance, alternatives=[shop]
    )
    offered, error = call(server, "ask", question="Total?")
    assert error is None and backend.questions.asked == []
    assert offered["status"] == "choose_source" and "rows" not in offered
    assert offered["recommended"] == {"id": 2, "name": "finance"}
    assert offered["alternatives"] == [{"id": 1, "name": "shop"}]
    assert "Ask the user" in offered["next"]

    backend.questions.suggestion = SourceSuggestion(
        question="Total?", alternatives=[shop, finance]
    )
    offered, _ = call(server, "ask", question="Total?")
    assert offered["recommended"] is None and len(offered["alternatives"]) == 2

    answer, _ = call(server, "ask", question="Total?", source="finance")
    assert answer["status"] == "success"
    assert backend.questions.asked == [(2, 2, "Total?")]

    # The other tools have no question to go by.
    for tool, arguments in (("describe_source", {}), ("run_sql", {"sql": "SELECT 1"})):
        _, error = call(server, tool, **arguments)
        assert "Say which data source to use" in error


def test_the_token_is_checked_on_every_call(backend):
    server = stdio_like(backend, "dlst_good")
    call(server, "list_sources")
    call(server, "list_sources")
    assert backend.auth.checks == 2

    del backend.auth.tokens["dlst_good"]
    _, error = call(server, "list_sources")
    assert error.endswith("Invalid access token.")


def test_tools_refuse_while_mcp_is_off(backend):
    backend.config.settings = Settings(mcp_enabled=False)
    _, error = call(stdio_like(backend, "dlst_good"), "list_sources")
    assert "turned off" in error
    assert backend.auth.checks == 0


def test_service_errors_become_tool_errors_without_internals(backend):
    server = stdio_like(backend, "dlst_good")
    _, error = call(server, "run_sql", sql="DELETE FROM orders")
    assert error.endswith("Only read-only SELECT queries are allowed.")

    backend.questions.failure = LLMRateLimitedError("429 from org_secret")
    _, error = call(server, "ask", question="Hi")
    assert "usage limit" in error and "org_secret" not in error

    backend.questions.failure = KeyError("secret internals")
    _, error = call(server, "ask", question="Hi")
    assert "secret internals" not in error
    assert "Something went wrong in Datalyst" in error


def test_rows_are_capped_by_the_admin_and_the_caller(backend):
    server = stdio_like(backend, "dlst_good")
    capped, _ = call(server, "run_sql", sql="SELECT n")
    assert capped["rows_returned"] == 4 and capped["truncated"] is True
    assert capped["row_count"] == 10  # all were read, so the number is known
    fewer, _ = call(server, "run_sql", sql="SELECT n", max_rows=2)
    assert fewer["rows"] == [[0], [1]]
    more, _ = call(server, "run_sql", sql="SELECT n", max_rows=100)
    assert more["rows_returned"] == 4


@pytest.mark.parametrize(
    "arguments",
    [
        {"question": ""},
        {"question": "x" * 2001},
        {"question": "ok", "max_rows": 0},
        {"question": "ok", "conversation_id": 0},
        {"question": "ok", "source": "s" * 201},
    ],
)
def test_bad_arguments_are_refused_before_anything_runs(backend, arguments):
    result, error = call(stdio_like(backend, "dlst_good"), "ask", **arguments)
    assert result is None and error
    assert backend.questions.asked == []


def test_describe_pages_and_searches(backend):
    server = stdio_like(backend, "dlst_good")
    first, _ = call(server, "describe_source", limit=1)
    assert first["total_tables"] == 2 and first["next_offset"] == 1
    assert first["tables"][0]["name"] == "public.orders"
    second, _ = call(server, "describe_source", offset=1, limit=1)
    assert second["tables"][0]["name"] == "public.customers"
    assert second["next_offset"] is None
    found, _ = call(server, "describe_source", search="who ordered")
    assert found["total_tables"] == 2


def test_what_a_person_says_about_a_source_is_shown():
    source = DataSourceInfo(id=1, name="shop", kind="postgresql")
    assert "description" not in describe_source_state(source)
    source.description = "Sales in euros"
    assert describe_source_state(source)["description"] == "Sales in euros"


def test_tables_show_keys_and_example_values_only_when_allowed():
    shown = describe_table(table(), with_example_values=True)
    columns = {c["name"]: c for c in shown["columns"]}
    assert columns["id"]["primary_key"] is True
    assert columns["customer_id"]["references"] == "public.customers.id"
    assert columns["customer_id"]["example_values"] == ["7", "9"]
    assert shown["description"] == "One row per order"

    hidden = describe_table(table(), with_example_values=False)
    assert all("example_values" not in c for c in hidden["columns"])


def test_names_only_sources_never_send_example_values(backend):
    backend.metastore.sources.items[0].llm_data_policy = LLMDataPolicy.NAMES
    described, _ = call(stdio_like(backend, "dlst_good"), "describe_source")
    assert all(
        "example_values" not in column
        for t in described["tables"]
        for column in t["columns"]
    )


def test_results_are_sent_as_plain_json():
    from datetime import date
    from decimal import Decimal

    result = QueryResult(
        columns=["day", "total"],
        rows=[[date(2026, 1, 2), Decimal("1.50")]],
        row_count=1,
    )
    assert describe_rows(result, 10)["rows"] == [["2026-01-02", 1.5]]


@pytest.mark.parametrize(
    ("headers", "token"),
    [
        ([(b"authorization", b"Bearer dlst_x")], "dlst_x"),
        ([(b"authorization", b"bearer   dlst_x  ")], "dlst_x"),
        ([(b"authorization", b"Basic dlst_x")], None),
        ([(b"authorization", b"Bearer")], None),
        ([], None),
    ],
)
def test_the_bearer_token_is_read_from_the_header(headers, token):
    assert bearer_token({"headers": headers}) == token


def test_the_stdio_command_needs_a_token(monkeypatch):
    from typer.testing import CliRunner

    from datalyst.cli import app

    monkeypatch.delenv("DATALYST_ACCESS_TOKEN", raising=False)
    result = CliRunner().invoke(app, ["mcp"])
    assert result.exit_code == 2
    assert "DATALYST_ACCESS_TOKEN" in result.output


@pytest.mark.parametrize(
    ("said", "source_id"),
    [("²", 3), ("2", 2), ("FINANCE", 2), ("ｆｉｎａｎｃｅ", 2), ("Ｂｏｏｋｓ", 4)],
)
def test_a_source_is_found_by_id_or_by_its_name(backend, said, source_id):
    for number, name in ((3, "²"), (4, "Ｂｏｏｋｓ")):
        source = DataSourceInfo(id=number, name=name, kind="postgresql")
        backend.metastore.sources.items.append(source)
    admin = Principal(user=ANALYST, sources=frozenset({1, 2, 3, 4}))
    assert find_source(backend, admin, said).id == source_id


@pytest.mark.parametrize("said", ["³", "9" * 5000])
def test_a_number_that_is_no_source_is_explained(backend, said):
    analyst = Principal(user=ANALYST, sources=frozenset({1}))
    with pytest.raises(ToolError, match="that you can use. Available: shop"):
        find_source(backend, analyst, said)


def test_an_answer_is_never_more_than_an_assistant_can_hold():
    def described(rows):
        result = QueryResult(columns=["a"], rows=rows, row_count=len(rows))
        return describe_rows(result, 1000)

    many = described([["x" * 15_000]] * 100)
    assert many["rows_returned"] == 13 and many["truncated"]
    assert many["row_count"] == 100 and not many["values_cut"]
    long = described([["x" * 90_000]])
    assert len(long["rows"][0][0]) < 21_000 and long["values_cut"]
    assert not long["truncated"]
    document = described([[{"text": "x" * 90_000}]])
    assert document["values_cut"] and len(document["rows"][0][0]) < 21_000
    small = [[1, None, "short", {"a": [1]}]]
    assert described(small)["rows"] == small
