"""The agent asks once to correct a query that runs, but may give wrong numbers."""

import pytest

from datalyst.agent import AnalystAgent
from datalyst.catalog import SchemaRetriever
from datalyst.catalog.retriever import Signals
from datalyst.core.models import (
    Column,
    DataSchema,
    ForeignKey,
    GlossaryTerm,
    Table,
    Turn,
)
from tests.unit.fakes import FakeDataSource, RecordingLLM, sql_reply

SCHEMA = DataSchema(
    tables=[
        Table(
            schema_name="public",
            name="orders",
            columns=[
                Column(name="id", data_type="integer"),
                Column(
                    name="status",
                    data_type="text",
                    description="Only paid orders count as revenue",
                ),
            ],
            primary_key=["id"],
        ),
        Table(
            schema_name="public",
            name="order_items",
            columns=[Column(name="order_id", data_type="integer")],
            foreign_keys=[
                ForeignKey(
                    column="order_id",
                    references_table="public.orders",
                    references_column="id",
                )
            ],
        ),
    ]
)
REPEATS = (
    "SELECT COUNT(o.id) FROM public.orders o "
    "JOIN public.order_items i ON i.order_id = o.id"
)
CORRECT = "SELECT COUNT(*) FROM public.orders"
FILTERED = "SELECT COUNT(*) FROM public.orders WHERE status = 'paid'"


def ask(*queries, max_attempts=3, **said_before):
    datasource = FakeDataSource()
    llm = RecordingLLM(*(sql_reply(query) for query in queries))
    agent = AnalystAgent(llm, datasource, max_attempts=max_attempts)
    return (
        agent.run("How many orders?", SCHEMA, **said_before),
        datasource.executed,
        llm,
    )


def test_a_query_that_repeats_rows_is_corrected_before_it_runs():
    state, executed, llm = ask(REPEATS, CORRECT)

    assert executed == [CORRECT]
    assert state["error"] is None
    assert "COUNT(o.id) uses rows of o several times" in llm.prompts[-1]
    assert "That query failed" not in llm.prompts[-1]


def test_the_same_query_is_run_when_the_model_stays_with_it():
    state, executed, _ = ask(REPEATS, REPEATS)

    assert executed == [REPEATS]
    assert state["error"] is None
    assert state["attempts"] == 2


def test_the_query_is_run_when_no_attempt_is_left():
    state, executed, _ = ask(REPEATS, max_attempts=1)

    assert executed == [REPEATS]
    assert state["error"] is None


def test_a_filter_nobody_asked_for_is_questioned_before_the_query_runs():
    state, executed, llm = ask(FILTERED, CORRECT)

    assert executed == [CORRECT]
    assert state["error"] is None
    assert "Only paid orders count as revenue" in llm.prompts[-1]
    assert "That query failed" not in llm.prompts[-1]


def test_a_filter_the_model_stays_with_is_kept():
    state, executed, _ = ask(FILTERED, FILTERED)

    assert executed == [FILTERED]
    assert state["attempts"] == 2


def test_both_checks_can_send_the_same_query_back():
    both = f"{REPEATS} WHERE o.status = 'paid'"
    state, executed, llm = ask(both, REPEATS, CORRECT)

    assert executed == [CORRECT]
    assert state["attempts"] == 3
    assert "uses rows of o several times" in llm.prompts[-1]


def test_a_count_for_each_customer_is_questioned_when_one_number_is_meant():
    grouped = "SELECT COUNT(*) FROM public.orders GROUP BY status"
    state, executed, llm = ask(grouped, CORRECT)

    assert executed == [CORRECT]
    assert state["error"] is None
    assert "once for every status" in llm.prompts[-1]


@pytest.mark.parametrize(
    "said_before",
    [
        {"turns": [Turn(question="Only count paid orders from now on", noted=True)]},
        {"memories": ["Orders means paid orders"]},
    ],
)
def test_a_filter_the_user_asked_for_earlier_is_not_questioned(said_before):
    state, executed, _ = ask(FILTERED, **said_before)

    assert executed == [FILTERED]
    assert state["attempts"] == 1


def test_a_filter_that_a_business_term_asks_for_is_not_questioned():
    class Knowing(SchemaRetriever):
        def _signals(self, schema, question, terms):
            return Signals(
                glossary=[GlossaryTerm(term="order", definition="A paid one")]
            )

    datasource = FakeDataSource()
    llm = RecordingLLM(sql_reply(FILTERED))
    AnalystAgent(llm, datasource, retriever=Knowing()).run("How many orders?", SCHEMA)

    assert datasource.executed == [FILTERED]


def test_the_filter_of_an_earlier_question_is_questioned():
    turn = Turn(question="What is our revenue?", query=FILTERED)
    _, executed, _ = ask(FILTERED, CORRECT, turns=[turn])

    assert executed == [CORRECT]
