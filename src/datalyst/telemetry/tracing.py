import json
import logging
import os
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any

from opentelemetry import trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import SpanProcessor, TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor, SpanExporter
from opentelemetry.trace import Span, Status, StatusCode

from datalyst import __version__
from datalyst.metastore.repositories.traces import (
    CHANNEL,
    OPERATION,
    SOURCE_ID,
    SUMMARY,
    USER_ID,
)

OPERATION_QUESTION = "question"
OPERATION_QUERY = "query"
OPERATION_JOB = "job"

MAX_TEXT = 8_000
MAX_PROMPT = 60_000

logger = logging.getLogger(__name__)

# The id of the HTTP request being served, set by the API middleware, so a
# trace can be matched with the API's request log.
request_id: ContextVar[str | None] = ContextVar("datalyst_request_id", default=None)

CHANNEL_WEB = "web"
CHANNEL_MCP = "mcp"
CHANNEL_WORKER = "worker"
# Where the operation being traced came from: the web app (and REST API), an AI
# tool over MCP, or the background worker.
channel: ContextVar[str] = ContextVar("datalyst_channel", default=CHANNEL_WEB)


@dataclass
class _State:
    provider: TracerProvider | None = None
    enabled: Callable[[], bool] = lambda: True
    prompts: Callable[[], bool] = lambda: True
    cleanups: list[Callable[[], None]] = field(default_factory=list)


_state = _State()


def configure(
    service: str,
    *,
    exporters: Sequence[SpanExporter] = (),
    processors: Sequence[SpanProcessor] = (),
    enabled: Callable[[], bool] = lambda: True,
    record_prompts: Callable[[], bool] = lambda: True,
    otlp: bool = True,
    cleanups: Sequence[Callable[[], None]] = (),
) -> TracerProvider:
    """Start tracing for this process. ``enabled`` and ``record_prompts`` are
    read while running, so admins can change them without a restart."""
    shutdown()
    provider = TracerProvider(
        resource=Resource.create(
            {"service.name": service, "service.version": __version__}
        )
    )
    for exporter in exporters:
        provider.add_span_processor(BatchSpanProcessor(exporter))
    for processor in processors:
        provider.add_span_processor(processor)
    if otlp and _otlp_configured():
        _add_otlp(provider)
    _state.provider = provider
    _state.enabled = enabled
    _state.prompts = record_prompts
    _state.cleanups = list(cleanups)
    return provider


def shutdown() -> None:
    """Send what is still buffered and stop tracing."""
    provider, cleanups = _state.provider, _state.cleanups
    _state.provider, _state.cleanups = None, []
    if provider is not None:
        provider.shutdown()
    for cleanup in cleanups:
        cleanup()


def tracing_enabled() -> bool:
    return _state.provider is not None and _safe(_state.enabled, False)


def record_prompts() -> bool:
    return tracing_enabled() and _safe(_state.prompts, False)


def tracer() -> trace.Tracer:
    if _state.provider is None:
        return trace.NoOpTracer()
    return _state.provider.get_tracer("datalyst", __version__)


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
    with tracer().start_as_current_span(name, record_exception=False) as span:
        set_attributes(
            span,
            **{
                OPERATION: kind,
                USER_ID: user_id,
                SOURCE_ID: source_id,
                SUMMARY: summary,
                CHANNEL: channel.get(),
                "datalyst.request_id": request_id.get(),
            },
            **attributes,
        )
        with _record_errors(span):
            yield span


@contextmanager
def step(name: str, **attributes: Any) -> Iterator[Span]:
    """A step inside an operation. Outside one nothing is recorded, so stray
    calls (a settings test, a CLI command) do not leave orphan spans."""
    if not trace.get_current_span().is_recording():
        yield trace.INVALID_SPAN
        return
    with tracer().start_as_current_span(name, record_exception=False) as span:
        set_attributes(span, **attributes)
        with _record_errors(span):
            yield span


# sqlglot's dialect names, as OpenTelemetry's db.system.name values.
DB_SYSTEMS = {"postgres": "postgresql"}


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
    return format(context.trace_id, "032x") if context.is_valid else None


def set_attributes(span: Span, **attributes: Any) -> None:
    if not span.is_recording():
        return
    for key, value in attributes.items():
        if value is None:
            continue
        span.set_attribute(key, _attribute(value))


def fail(span: Span, message: str) -> None:
    span.set_status(Status(StatusCode.ERROR, message[:MAX_TEXT]))


def text(value: str, limit: int = MAX_TEXT) -> str:
    return value if len(value) <= limit else value[: limit - 15] + "... (truncated)"


def json_text(value: Any, limit: int = MAX_PROMPT) -> str:
    return text(json.dumps(value, default=str, ensure_ascii=False), limit)


@contextmanager
def _record_errors(span: Span) -> Iterator[None]:
    try:
        yield
    except BaseException as e:
        if span.is_recording():
            span.record_exception(e)
            fail(span, f"{type(e).__name__}: {e}")
        raise


def _attribute(value: Any) -> Any:
    if isinstance(value, bool | int | float):
        return value
    if isinstance(value, str):
        return text(value)
    if isinstance(value, list | tuple | set):
        items = list(value)
        if all(isinstance(v, str) for v in items):
            return [text(v) for v in items]
        if all(isinstance(v, bool | int | float) for v in items):
            return items
    return json_text(value, MAX_TEXT)


def _safe(check: Callable[[], bool], default: bool) -> bool:
    try:
        return bool(check())
    except Exception:
        logger.debug("Could not read a tracing setting", exc_info=True)
        return default


def _otlp_configured() -> bool:
    return bool(
        os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT")
        or os.getenv("OTEL_EXPORTER_OTLP_TRACES_ENDPOINT")
    )


def _add_otlp(provider: TracerProvider) -> None:
    try:
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import (
            OTLPSpanExporter,
        )
    except ImportError:
        logger.warning(
            "OTEL_EXPORTER_OTLP_ENDPOINT is set, but the OTLP exporter is not "
            "installed; install datalyst[otlp] to send traces to a collector."
        )
        return
    provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter()))
    logger.info("Sending traces to an OpenTelemetry collector as well")
