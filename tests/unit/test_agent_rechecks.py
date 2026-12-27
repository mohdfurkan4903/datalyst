"""The agent asks once to correct a query that uses rows several times."""

from datalyst.agent import AnalystAgent
from datalyst.core.models import Column, DataSchema, ForeignKey, Table
from tests.unit.fakes import FakeDataSource, RecordingLLM, sql_reply

SCHEMA = DataSchema(
    tables=[
        Table(
            schema_name="public",
            name="orders",
            columns=[Column(name="id", data_type="integer")],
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


def ask(*queries, max_attempts=3):
    datasource = FakeDataSource()
    llm = RecordingLLM(*(sql_reply(query) for query in queries))
    agent = AnalystAgent(llm, datasource, max_attempts=max_attempts)
    return agent.run("How many orders?", SCHEMA), datasource.executed, llm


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
