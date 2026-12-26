import logging
import time

import pytest
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import (
    InMemorySpanExporter,
)

from datalyst import telemetry
from datalyst.agent import AnalystAgent
from datalyst.core.models import Column, DataSchema, LogEntry, Table
from datalyst.telemetry.llm import LLMTracer
from datalyst.telemetry.store import MetastoreLogHandler, span_record
from tests.unit.fakes import FakeDataSource, failing_on, sql_reply

SCHEMA = DataSchema(
    tables=[
        Table(
            schema_name="public",
            name="orders",
            columns=[Column(name="id", data_type="integer")],
            primary_key=["id"],
        )
    ]
)


@pytest.fixture
def spans():
    exporter = InMemorySpanExporter()
    settings = {"enabled": True, "prompts": True}
    telemetry.configure(
        "test",
        processors=[SimpleSpanProcessor(exporter)],
        enabled=lambda: settings["enabled"],
        record_prompts=lambda: settings["prompts"],
        otlp=False,
    )
    exporter.settings = settings
    yield exporter
    telemetry.shutdown()


def traced_llm(*replies: str) -> GenericFakeChatModel:
    messages = [
        AIMessage(
            reply,
            usage_metadata={
                "input_tokens": 120,
                "output_tokens": 8,
                "total_tokens": 128,
            },
        )
        for reply in replies
    ]
    return GenericFakeChatModel(
        messages=iter(messages), callbacks=[LLMTracer("groq", "test-model")]
    )


def by_name(exporter: InMemorySpanExporter) -> dict:
    return {span.name: span for span in exporter.get_finished_spans()}


def test_a_question_is_one_trace_with_a_span_per_step(spans):
    agent = AnalystAgent(
        traced_llm(sql_reply("SELECT count(*) FROM public.orders")), FakeDataSource()
    )
    with telemetry.operation(
        telemetry.OPERATION_QUESTION, "question", user_id=7, summary="How many?"
    ):
        trace_id = telemetry.current_trace_id()
        agent.run("How many orders?", SCHEMA)

    found = by_name(spans)
    assert {"question", "agent retrieve", "agent generate", "agent validate"} <= set(
        found
    )
    assert {span.context.trace_id for span in found.values()} == {int(trace_id, 16)}

    root = found["question"]
    assert root.attributes["datalyst.operation"] == "question"
    assert root.attributes["datalyst.user_id"] == 7

    chat = found["chat test-model"]
    assert chat.parent.span_id == found["agent generate"].context.span_id
    assert chat.attributes["gen_ai.provider.name"] == "groq"
    assert chat.attributes["gen_ai.usage.input_tokens"] == 120
    assert chat.attributes["gen_ai.usage.output_tokens"] == 8
    assert "How many orders?" in chat.attributes["gen_ai.input.messages"]
    assert "SELECT count(*)" in chat.attributes["gen_ai.output.messages"]

    query = found["query postgresql"]
    assert query.parent.span_id == found["agent execute"].context.span_id
    assert query.attributes["db.query.text"] == "SELECT count(*) FROM public.orders"
    assert query.attributes["db.response.returned_rows"] == 1


BAD = "SELECT id FROM public.orders WHERE id > 0"


def test_a_failed_query_marks_its_steps_as_errors(spans):
    agent = AnalystAgent(
        traced_llm(sql_reply(BAD), sql_reply("SELECT 1")),
        FakeDataSource(execute=failing_on(BAD)),
    )
    with telemetry.operation(telemetry.OPERATION_QUESTION, "question"):
        agent.run("How many orders?", SCHEMA)

    queries = [s for s in spans.get_finished_spans() if s.name == "query postgresql"]
    assert [q.status.is_ok for q in queries] == [False, True]
    executes = [s for s in spans.get_finished_spans() if s.name == "agent execute"]
    assert "datalyst.error" in executes[0].attributes


def test_prompts_are_left_out_when_not_allowed(spans):
    spans.settings["prompts"] = False
    agent = AnalystAgent(traced_llm(sql_reply("SELECT 1")), FakeDataSource())
    with telemetry.operation(telemetry.OPERATION_QUESTION, "question"):
        agent.run("How many orders?", SCHEMA)

    chat = by_name(spans)["chat test-model"]
    assert "gen_ai.input.messages" not in chat.attributes
    assert "gen_ai.output.messages" not in chat.attributes
    assert chat.attributes["gen_ai.usage.input_tokens"] == 120


def test_steps_outside_an_operation_are_not_recorded(spans):
    agent = AnalystAgent(traced_llm(sql_reply("SELECT 1")), FakeDataSource())
    agent.run("How many orders?", SCHEMA)

    assert spans.get_finished_spans() == ()


def test_no_trace_id_is_given_out_when_tracing_is_off(spans):
    spans.settings["enabled"] = False
    with telemetry.operation(telemetry.OPERATION_QUESTION, "question"):
        assert telemetry.current_trace_id() is None


def test_an_exception_is_recorded_on_the_operation(spans):
    with (
        pytest.raises(ValueError),
        telemetry.operation(telemetry.OPERATION_QUERY, "query"),
    ):
        raise ValueError("boom")

    span = by_name(spans)["query"]
    assert not span.status.is_ok
    assert span.events[0].name == "exception"


def test_long_values_are_cut_short(spans):
    with telemetry.operation(
        telemetry.OPERATION_QUERY, "query", summary="x" * 50_000
    ) as span:
        pass
    summary = by_name(spans)["query"].attributes["datalyst.summary"]
    assert len(summary) <= telemetry.attributes.MAX_TEXT
    assert summary.endswith("(truncated)")
    assert span is not None


def test_spans_are_stored_as_plain_records(spans):
    with (
        telemetry.operation(
            telemetry.OPERATION_QUESTION,
            "question",
            user_id=3,
            **{"x.tables": ["a", "b"]},
        ),
        telemetry.step("agent generate"),
    ):
        pass

    records = [span_record(s) for s in spans.get_finished_spans()]
    child, root = records
    assert child.parent_span_id == root.span_id
    assert len(root.trace_id) == 32 and len(root.span_id) == 16
    assert root.attributes["x.tables"] == ["a", "b"]
    assert root.service == "test"
    assert root.duration_ms >= 0


class RecordingTraces:
    def __init__(self) -> None:
        self.logs: list[LogEntry] = []

    def save_logs(self, logs):
        self.logs.extend(logs)


def test_log_lines_inside_a_trace_are_kept_with_its_id(spans):
    store = RecordingTraces()
    handler = MetastoreLogHandler(store, "test", flush_every=60)
    log = logging.getLogger("datalyst.test_telemetry")
    log.addHandler(handler)
    log.setLevel(logging.INFO)
    try:
        log.info("outside a trace, too quiet to keep")
        log.warning("outside a trace, but a warning")
        with telemetry.operation(telemetry.OPERATION_QUESTION, "question"):
            trace_id = telemetry.current_trace_id()
            log.info("inside the trace")
        logging.getLogger("datalyst.telemetry.store").warning("never stored")
        handler.flush()
    finally:
        log.removeHandler(handler)
        handler.close()

    assert [(r.message, r.trace_id) for r in store.logs] == [
        ("outside a trace, but a warning", None),
        ("inside the trace", trace_id),
    ]
    assert store.logs[1].level == "INFO"


def test_problems_are_kept_for_admins_even_without_traces():
    store = RecordingTraces()
    handler = MetastoreLogHandler(store, "test", enabled=lambda: False, flush_every=60)
    try:
        for level in (logging.INFO, logging.WARNING, logging.ERROR):
            record = logging.LogRecord("x", level, "", 1, "a line", None, None)
            with telemetry.operation(telemetry.OPERATION_QUESTION, "question"):
                handler.emit(record)
        handler.flush()
    finally:
        handler.close()
    assert [line.level for line in store.logs] == ["WARNING", "ERROR"]


def test_a_trace_is_saved_before_someone_can_open_it():
    exporter = InMemorySpanExporter()
    telemetry.configure("test", exporters=[exporter], otlp=False)
    try:
        with telemetry.operation(telemetry.OPERATION_QUESTION, "question"):
            pass
        give_up_at = time.monotonic() + 3
        while not exporter.get_finished_spans() and time.monotonic() < give_up_at:
            time.sleep(0.05)
        assert [span.name for span in exporter.get_finished_spans()] == ["question"]
    finally:
        telemetry.shutdown()
