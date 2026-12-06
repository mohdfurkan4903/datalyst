"""Write spans and log lines to the metastore, off the request path."""

import logging
import queue
import threading
from collections.abc import Callable, Sequence
from datetime import UTC, datetime

from opentelemetry import trace
from opentelemetry.sdk.trace import ReadableSpan
from opentelemetry.sdk.trace.export import SpanExporter, SpanExportResult
from opentelemetry.trace import StatusCode

from datalyst.core.models import LogEntry, SpanRecord
from datalyst.metastore.repositories.traces import TraceRepository
from datalyst.telemetry.tracing import MAX_TEXT, json_text, text

STATUS = {StatusCode.OK: "ok", StatusCode.ERROR: "error", StatusCode.UNSET: "unset"}

# Loggers whose lines are never stored: this module's own (a failing write
# must not log into itself) and the database driver it writes through.
SKIPPED_LOGGERS = ("datalyst.telemetry", "psycopg")

_quiet = logging.getLogger("datalyst.telemetry.store")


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
            self._traces.save_spans([span_record(s) for s in spans])
        except Exception:  # noqa: BLE001 - tracing must never break a request
            _quiet.warning("Could not store %d span(s)", len(spans), exc_info=True)
            return SpanExportResult.FAILURE
        return SpanExportResult.SUCCESS

    def shutdown(self) -> None:
        pass


def span_record(span: ReadableSpan) -> SpanRecord:
    context = span.get_span_context()
    start, end = span.start_time or 0, span.end_time or span.start_time or 0
    return SpanRecord(
        trace_id=format(context.trace_id, "032x"),
        span_id=format(context.span_id, "016x"),
        parent_span_id=format(span.parent.span_id, "016x") if span.parent else None,
        name=span.name,
        service=str(span.resource.attributes.get("service.name", "datalyst")),
        status=STATUS.get(span.status.status_code, "unset"),
        status_message=span.status.description,
        started_at=_time(start),
        duration_ms=(end - start) / 1_000_000,
        attributes=_plain(dict(span.attributes or {})),
        events=[
            {
                "name": event.name,
                "time": _time(event.timestamp).isoformat(),
                "attributes": _plain(dict(event.attributes or {})),
            }
            for event in span.events
        ],
    )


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
            target=self._run, name="datalyst-log-writer", daemon=True
        )
        self._thread.start()

    def emit(self, record: logging.LogRecord) -> None:
        if record.name.startswith(SKIPPED_LOGGERS):
            return
        context = trace.get_current_span().get_span_context()
        if not context.is_valid and record.levelno < self._untraced_level:
            return
        try:
            entry = LogEntry(
                created_at=_time(int(record.created * 1_000_000_000)),
                level=record.levelname,
                logger=record.name,
                message=text(self.format(record), MAX_TEXT),
                service=self._service,
                trace_id=format(context.trace_id, "032x") if context.is_valid else None,
                span_id=format(context.span_id, "016x") if context.is_valid else None,
            )
            self._queue.put_nowait(entry)
        except queue.Full:
            pass
        except Exception:  # noqa: BLE001 - logging must never raise
            self.handleError(record)

    def flush(self) -> None:
        batch: list[LogEntry] = []
        while True:
            try:
                batch.append(self._queue.get_nowait())
            except queue.Empty:
                break
        if not batch:
            return
        try:
            if self._enabled():
                self._traces.save_logs(batch)
        except Exception:  # noqa: BLE001 - keep the writer thread alive
            _quiet.warning("Could not store %d log line(s)", len(batch), exc_info=True)

    def close(self) -> None:
        self._stop.set()
        self._thread.join(timeout=5)
        self.flush()
        super().close()

    def _run(self) -> None:
        while not self._stop.wait(self._flush_every):
            self.flush()


def _time(nanoseconds: int) -> datetime:
    return datetime.fromtimestamp(nanoseconds / 1_000_000_000, UTC)


def _plain(attributes: dict) -> dict:
    """Attribute values as JSON-ready values (OpenTelemetry keeps tuples)."""
    plain = {}
    for key, value in attributes.items():
        if isinstance(value, tuple | list):
            plain[key] = list(value)
        elif isinstance(value, bool | int | float | str) or value is None:
            plain[key] = value
        else:
            plain[key] = json_text(value)
    return plain
