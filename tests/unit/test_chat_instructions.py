"""Instructions typed in chat: which tables, columns and formulas to use."""

import pytest

from datalyst.agent import AnalystAgent
from datalyst.agent.memory import render_conversation
from datalyst.agent.parsing import is_noted
from datalyst.catalog.named_tables import named_tables, tables_to_show, unknown_names
from datalyst.core.guidance import gives_guidance
from datalyst.core.models import Column, DataSchema, Table, Turn
from tests.unit.fakes import FakeDataSource, fake_llm, large_schema, sql_reply


def table(name, *columns, schema="public"):
    return Table(
        schema_name=schema,
        name=name,
        columns=[Column(name=c, data_type="text") for c in columns],
    )


SCHEMA = DataSchema(
    tables=[
        table("orders", "id", "net_amt"),
        table("orders", "id", schema="archive"),
        table("cust_addr", "id", "ctry_cd"),
        table("Order Details", "id"),
        table("a", "id", "shared_col"),
        table("b", "id", "shared_col"),
        table("c", "id", "shared_col"),
        table("d", "id", "shared_col"),
    ]
)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Use CUST_ADDR for the country", ["public.cust_addr"]),
        ("take it from archive.orders", ["archive.orders"]),
        ("use orders", ["public.orders", "archive.orders"]),
        ("sum net_amt", ["public.orders"]),
        ("use order details please", ["public.Order Details"]),
        ("group by shared_col", []),
        ("my_cust_addr_old and reorders", []),
        ("use missing_table", []),
        ("", []),
    ],
)
def test_finds_the_tables_a_user_names(text, expected):
    assert named_tables(SCHEMA, text) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("how many orders?", []),
        ("use the orders table", ["public.orders", "archive.orders"]),
        ("from public.orders", ["public.orders"]),
        ("count cust_addr", ["public.cust_addr"]),
    ],
)
def test_an_ordinary_word_in_a_question_is_not_taken_for_a_table(text, expected):
    assert named_tables(SCHEMA, text, certain=True) == expected


def test_the_latest_instruction_and_the_closest_memory_come_first():
    shown = tables_to_show(
        SCHEMA,
        "How many active customers?",
        ["use cust_addr", "use archive.orders"],
        ["fees are in b table", "active customers have a row in a table"],
        limit=3,
    )

    assert shown == ["archive.orders", "public.cust_addr", "public.a"]


REWRITE = "QUESTION: How many customers per country?\nTERMS: customers, country"
HIDDEN = "ops.telemetry_batch_7"


def ask(llm, question, turns=(), memories=(), **options):
    agent = AnalystAgent(llm, FakeDataSource(), **options)
    return agent.run(question, large_schema(), turns, memories)


def test_a_table_named_earlier_in_the_chat_reaches_the_model():
    turns = [Turn(question="Use telemetry_batch_7 for countries", noted=True)]

    state = ask(fake_llm(REWRITE, sql_reply("SELECT 1")), "Customers?", turns)

    assert HIDDEN in state["tables"]
    prompt = state["messages"][1].content
    assert "Instruction: Use telemetry_batch_7 for countries" in prompt


def test_a_table_named_in_a_memory_reaches_the_model():
    memories = ["Active customers have a row in telemetry_batch_7"]

    state = ask(
        fake_llm(REWRITE, sql_reply("SELECT 1")), "Customers?", memories=memories
    )

    assert HIDDEN in state["tables"]


def test_a_named_table_is_kept_when_the_model_narrows_the_list():
    turns = [Turn(question="Use telemetry_batch_7", noted=True)]
    llm = fake_llm(REWRITE, "public.customers", sql_reply("SELECT 1"))

    state = ask(llm, "Customers?", turns, select_above=0)

    assert {HIDDEN, "public.customers"} <= set(state["tables"])


@pytest.mark.parametrize(
    "reply",
    [
        "NOTED",
        "NOTED.",
        "`NOTED`",
        "```\nNOTED\n```",
        "```sql\nSELECT 'NOTED';\n```",
        "```sql\nselect 'NOTED' AS status\n```",
        "```sql\nSELECT 'NOTED' FROM dual\n```",
    ],
)
def test_a_message_with_only_an_instruction_runs_nothing(reply):
    datasource = FakeDataSource()
    agent = AnalystAgent(fake_llm(reply), datasource)

    state = agent.run("Use cust_addr for the country", SCHEMA)

    assert state["noted"] is True
    assert state["error"] is None and state["query"] is None
    assert datasource.executed == []


def test_other_replies_are_not_taken_for_an_instruction():
    assert not is_noted(sql_reply("SELECT 'NOTED' FROM orders"))
    assert not is_noted(sql_reply("SELECT 'NOTED', count(*) FROM orders"))
    assert not is_noted("NOTED but here is more")


def test_instructions_are_labelled_in_the_conversation():
    shown = render_conversation(
        [Turn(question="Use cust_addr", noted=True), Turn(question="How many?")]
    )

    assert "1. Instruction: Use cust_addr" in shown
    assert "2. Question: How many?" in shown


SHAPES = DataSchema(
    tables=[
        table("ledger", "id", "posted", "netAmt"),
        table("orders", "id", "address.city", "status"),
        table("people", "id", "name"),
        table("users", "id", "name"),
        table("staff", "id", "name"),
        table("teams", "id", "name"),
    ]
)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Revenue is in ledger", ["public.ledger"]),
        ("use the ledger collection", ["public.ledger"]),
        ("Use ledger. What was revenue?", ["public.ledger"]),
        ("sum ledger.posted by month", ["public.ledger"]),
        ("use netAmt for revenue", ["public.ledger"]),
        ("use the posted column", ["public.ledger"]),
        ("group by address.city", ["public.orders"]),
        ("group by orders.address.city.", ["public.orders"]),
        ("use the name column", []),
        ("who posted the most orders?", []),
        ("how many people and users?", []),
    ],
)
def test_finds_tables_and_columns_however_they_are_named(text, expected):
    assert named_tables(SHAPES, text, certain=True) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Take the city from table cust_adr", ["cust_adr"]),
        ("use net_amount for revenue", ["net_amount"]),
        ("Take the city from cust_adr", ["cust_adr"]),
        ("Take the city from orders", []),
        ("use the netAmount field", ["netAmount"]),
        ("use ledger.net_amount", ["ledger.net_amount"]),
        ("use ledger.netAmt", []),
        ("use public.ledger", []),
        ("orders with status in_transit", []),
        ("add a column net_rev = netAmt * 2", []),
        ("use net_rev = netAmt * 2", []),
        ("show the result in a column called net_rev", []),
        ("use euros", []),
        ("how many orders?", []),
    ],
)
def test_names_that_do_not_exist_are_spotted(text, expected):
    assert unknown_names(SHAPES, text) == expected


def test_the_model_is_told_about_a_name_that_does_not_exist():
    agent = AnalystAgent(fake_llm(sql_reply("SELECT 1")), FakeDataSource())
    turns = [Turn(question="Take the country from cust_adr", noted=True)]

    prompt = agent.run("How many?", SCHEMA, turns)["messages"][1].content

    assert "Not in this database" in prompt and "cust_adr." in prompt


@pytest.mark.parametrize("count", [20, 21, 30])
def test_a_small_schema_is_shown_whole(count):
    schema = DataSchema(
        tables=[table(f"t{i}", "id") for i in range(count - 1)]
        + [table("zz_target", "net_amt")]
    )
    agent = AnalystAgent(fake_llm(sql_reply("SELECT 1")), FakeDataSource())

    state = agent.run("Revenue?", schema)

    assert len(state["tables"]) == count and "public.zz_target" in state["tables"]


def test_an_instruction_is_not_crowded_out_by_later_questions():
    names = [t.name for t in large_schema().tables][:14]
    turns = [
        Turn(question="Use telemetry_batch_7 for countries", noted=True),
        *(Turn(question=f"show {a}_x and table {a}", query="SELECT 1") for a in names),
    ]

    state = ask(fake_llm(REWRITE, sql_reply("SELECT 1")), "Customers?", turns)

    assert HIDDEN in state["tables"]


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Net revenue = total - fee. What was it in May?", True),
        ("Take the country from cust_addr. How many?", True),
        ("How many orders were placed in May?", False),
        ("Top 5 customers", False),
    ],
)
def test_spots_a_question_that_says_how_to_answer(text, expected):
    assert gives_guidance(text) is expected
