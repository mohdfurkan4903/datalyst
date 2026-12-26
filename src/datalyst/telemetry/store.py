"""Write spans and log lines to the metastore, off the request path."""

import logging
import queue
import threading
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime
from typing import Any

from opentelemetry import trace
from opentelemetry.sdk.trace import Event, ReadableSpan
from opentelemetry.sdk.trace.export import SpanExporter, SpanExportResult
from opentelemetry.trace import SpanContext, StatusCode

from datalyst.core.models import LogEntry, SpanRecord
from datalyst.metastore.repositories.traces import TraceRepository
from datalyst.telemetry.attributes import json_text, text

STATUS_NAMES = {
    StatusCode.OK: "ok",
    StatusCode.ERROR: "error",
    StatusCode.UNSET: "unset",
}

# Loggers whose lines are never stored: this module's own (a failing write
# must not log into itself) and the database driver it writes through.
SKIPPED_LOGGERS = ("datalyst.telemetry", "psycopg")
PROBLEMS = frozenset({"WARNING", "ERROR", "CRITICAL"})

logger = logging.getLogger(__name__)


class MetastoreSpanExporter(SpanExporter):
    """Stores finished spans; used behind a BatchSpanProcessor."""

    def __init__(
        self,
        traces: TraceRepository,
        enabled: Callable[[], bool] = lambda: True,
    ) -> None:
        self._traces = traces
        self._enabled = enabled

    def export(self, spans: Sequence[ReadableSpan]) -> SpanExportResult:
        try:
            if not self._enabled():
                return SpanExportResult.SUCCESS
            self._traces.save_spans([span_record(span) for span in spans])
        except Exception:  # tracing must never break a request
            logger.warning("Could not store %d span(s)", len(spans), exc_info=True)
            return SpanExportResult.FAILURE
        return SpanExportResult.SUCCESS

    def shutdown(self) -> None:
        pass


def span_record(span: ReadableSpan) -> SpanRecord:
    context = span.get_span_context()
    started = span.start_time or 0
    ended = span.end_time or started
    return SpanRecord(
        trace_id=trace.format_trace_id(context.trace_id),
        span_id=trace.format_span_id(context.span_id),
        parent_span_id=(
            trace.format_span_id(span.parent.span_id) if span.parent else None
        ),
        name=span.name,
        service=str(span.resource.attributes.get("service.name", "datalyst")),
        status=STATUS_NAMES.get(span.status.status_code, "unset"),
        status_message=span.status.description,
        started_at=_as_datetime(started),
        duration_ms=(ended - started) / 1_000_000,
        attributes=_as_json_values(span.attributes),
        events=[_event_record(event) for event in span.events],
    )


def _event_record(event: Event) -> dict[str, Any]:
    return {
        "name": event.name,
        "time": _as_datetime(event.timestamp).isoformat(),
        "attributes": _as_json_values(event.attributes),
    }


def _as_json_values(attributes: Mapping[str, Any] | None) -> dict[str, Any]:
    return {key: _as_json_value(value) for key, value in (attributes or {}).items()}


def _as_json_value(value: Any) -> Any:
    if isinstance(value, tuple | list):  # OpenTelemetry keeps tuples
        return list(value)
    if value is None or isinstance(value, bool | int | float | str):
        return value
    return json_text(value)


class MetastoreLogHandler(logging.Handler):
    """Stores log lines: every line at ``level`` or above written during a
    trace (so the trace shows its own logs), and warnings and errors from
    anywhere else. Lines are queued and written by a background thread."""

    def __init__(
        self,
        traces: TraceRepository,
        service: str,
        *,
        enabled: Callable[[], bool] = lambda: True,
        level: int = logging.INFO,
        untraced_level: int = logging.WARNING,
        flush_every: float = 1.0,
        capacity: int = 10_000,
    ) -> None:
        super().__init__(level)
        self._traces = traces
        self._service = service
        self._enabled = enabled
        self._untraced_level = untraced_level
        self._flush_every = flush_every
        self._queue: queue.Queue[LogEntry] = queue.Queue(capacity)
        self._stop = threading.Event()
        self.setFormatter(logging.Formatter("%(message)s"))
        self._thread = threading.Thread(
            target=self._write_until_closed, name="datalyst-log-writer", daemon=True
        )
        self._thread.start()

    def emit(self, record: logging.LogRecord) -> None:
        if record.name.startswith(SKIPPED_LOGGERS):
            return
        context = trace.get_current_span().get_span_context()
        if not context.is_valid and record.levelno < self._untraced_level:
            return
        try:
            self._queue.put_nowait(self._entry(record, context))
        except queue.Full:
            pass  # losing a line is better than making the request wait
        except Exception:  # noqa: BLE001 - logging must never raise
            self.handleError(record)

    def _entry(self, record: logging.LogRecord, context: SpanContext) -> LogEntry:
        is_traced = context.is_valid
        return LogEntry(
            created_at=_as_datetime(int(record.created * 1_000_000_000)),
            level=record.levelname,
            logger=record.name,
            message=text(self.format(record)),
            service=self._service,
            trace_id=trace.format_trace_id(context.trace_id) if is_traced else None,
            span_id=trace.format_span_id(context.span_id) if is_traced else None,
        )

    def flush(self) -> None:
        entries = self._take_queued()
        try:
            if not self._enabled():
                # Without traces too, an admin finds what went wrong.
                entries = [entry for entry in entries if entry.level in PROBLEMS]
            if entries:
                self._traces.save_logs(entries)
        except Exception:  # keep the writer thread alive
            logger.warning(
                "Could not store %d log line(s)", len(entries), exc_info=True
            )

    def _take_queued(self) -> list[LogEntry]:
        entries = []
        while True:
            try:
                entries.append(self._queue.get_nowait())
            except queue.Empty:
                return entries

    def close(self) -> None:
        self._stop.set()
        self._thread.join(timeout=5)
        self.flush()
        super().close()

    def _write_until_closed(self) -> None:
        while not self._stop.wait(self._flush_every):
            self.flush()


def _as_datetime(nanoseconds: int) -> datetime:
    return datetime.fromtimestamp(nanoseconds / 1_000_000_000, UTC)
