"""Counting what the AI model is used for."""

from uuid import uuid4

import pytest
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage
from langchain_core.outputs import LLMResult

from datalyst.cli.process import ready_metastore
from datalyst.core.exceptions import (
    DatabaseUnreachableError,
    MetastoreError,
    QueryExecutionError,
    reading_failed,
)
from datalyst.llm.usage import UsageCounter, counted, first_generation
from datalyst.metastore.pool import create_pool


def model(*usages):
    replies = [AIMessage("ok", usage_metadata=u) for u in usages]
    return GenericFakeChatModel(messages=iter(replies), callbacks=[UsageCounter("p:m")])


def tokens(sent, received):
    return {
        "input_tokens": sent,
        "output_tokens": received,
        "total_tokens": sent + received,
    }


def test_calls_are_counted_also_when_the_question_fails():
    recorded = []
    llm = model(tokens(10, 2), None, tokens(5, 1))

    def record(source, calls):
        recorded.append((source, calls))

    def ask():
        with counted("question", record) as count:
            llm.invoke("a")
            llm.invoke("b")
            count.source_id = 7
            raise RuntimeError

    with pytest.raises(RuntimeError):
        ask()
    llm.invoke("not inside")
    ((source, calls),) = recorded
    assert source == 7
    assert [(c.purpose, c.model, c.input_tokens, c.output_tokens) for c in calls] == [
        ("question", "p:m", 10, 2),
        ("question", "p:m", None, None),
    ]


def test_a_statistic_never_costs_the_answer():
    def broken(*_):
        raise MetastoreError("gone")

    with counted("question", broken):
        model(tokens(1, 1)).invoke("a")


def test_an_unreachable_database_is_told_apart():
    gone = reading_failed("Could not connect to db:1521", "read the tables")
    assert isinstance(gone, DatabaseUnreachableError)
    other = reading_failed("no permission", "read the tables")
    assert type(other) is QueryExecutionError
    assert str(other) == "Could not read the tables: no permission"


def test_a_missing_metastore_is_one_clear_line(caplog):
    url = "postgresql://someone:secret-word@127.0.0.1:1/x"
    with pytest.raises(MetastoreError) as e:
        create_pool(url, timeout=0.5)
    text = str(e.value)
    assert "DATALYST_METASTORE_URL" in text and "Connection refused" in text
    assert "secret-word" not in text and "\n" not in text
    assert not caplog.records


def test_the_server_says_so_before_it_starts(monkeypatch, capsys):
    monkeypatch.setenv(
        "DATALYST_METASTORE_URL", "postgresql://a:b@127.0.0.1:1/x?connect_timeout=1"
    )
    from typer import Exit

    with pytest.raises(Exit) as e, ready_metastore():
        pass
    assert e.value.exit_code != 0
    assert "Cannot connect to Datalyst's own database" in capsys.readouterr().err


def test_the_time_of_a_call_is_counted():
    recorded = []
    with counted("question", lambda source, calls: recorded.extend(calls)):
        model(tokens(1, 1)).invoke("a")
    assert recorded[0].duration_ms is not None


def test_an_answer_without_choices_is_counted_too():
    recorded, counter = [], UsageCounter("p:m")
    with counted("question", lambda source, calls: recorded.extend(calls)):
        counter.on_llm_end(LLMResult(generations=[[]]), run_id=uuid4())
    assert len(recorded) == 1
    assert first_generation(LLMResult(generations=[])) is None
