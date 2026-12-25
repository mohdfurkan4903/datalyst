from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any

from opentelemetry import trace
from opentelemetry.trace import Span

from datalyst.metastore.repositories.traces import (
    CHANNEL,
    OPERATION,
    SOURCE_ID,
    SUMMARY,
    USER_ID,
)
from datalyst.telemetry.attributes import fail, set_attributes
from datalyst.telemetry.tracing import tracer, tracing_enabled

OPERATION_QUESTION = "question"
OPERATION_QUERY = "query"
OPERATION_JOB = "job"

# The id of the HTTP request being served, set by the API middleware, so a
# trace can be matched with the API's request log.
request_id: ContextVar[str | None] = ContextVar("datalyst_request_id", default=None)

CHANNEL_WEB = "web"
CHANNEL_MCP = "mcp"
CHANNEL_WORKER = "worker"
# Where the operation being traced came from: the web app (and REST API), an AI
# tool over MCP, or the background worker.
channel: ContextVar[str] = ContextVar("datalyst_channel", default=CHANNEL_WEB)

# sqlglot's dialect names, as OpenTelemetry's db.system.name values.
DB_SYSTEMS = {"postgres": "postgresql"}


@contextmanager
def operation(
    kind: str,
    name: str,
    *,
    user_id: int | None = None,
    source_id: int | None = None,
    summary: str | None = None,
    **attributes: Any,
) -> Iterator[Span]:
    """A traced operation: a question, a query or a job. It is listed on the
    Activity page; the steps inside it become its child spans."""
    about_operation = {
        OPERATION: kind,
        USER_ID: user_id,
        SOURCE_ID: source_id,
        SUMMARY: summary,
        CHANNEL: channel.get(),
        "datalyst.request_id": request_id.get(),
    }
    with _recorded_span(name, dict(**about_operation, **attributes)) as span:
        yield span


@contextmanager
def step(name: str, **attributes: Any) -> Iterator[Span]:
    """A step inside an operation. Outside one nothing is recorded, so stray
    calls (a settings test, a CLI command) do not leave orphan spans."""
    if not trace.get_current_span().is_recording():
        yield trace.INVALID_SPAN
        return
    with _recorded_span(name, attributes) as span:
        yield span


@contextmanager
def query_span(dialect: str, sql: str) -> Iterator[Span]:
    """A query against a data source, named and described the OpenTelemetry way."""
    system = DB_SYSTEMS.get(dialect, dialect)
    with step(
        f"query {system}", **{"db.system.name": system, "db.query.text": sql}
    ) as span:
        yield span


def current_trace_id() -> str | None:
    """The id of the trace being recorded, when it will be stored."""
    if not tracing_enabled():
        return None
    context = trace.get_current_span().get_span_context()
    return trace.format_trace_id(context.trace_id) if context.is_valid else None


@contextmanager
def _recorded_span(name: str, attributes: Mapping[str, Any]) -> Iterator[Span]:
    """A span that also shows the error it ended with."""
    with tracer().start_as_current_span(name, record_exception=False) as span:
        set_attributes(span, **attributes)
        try:
            yield span
        except BaseException as e:
            if span.is_recording():
                span.record_exception(e)
                fail(span, f"{type(e).__name__}: {e}")
            raise
