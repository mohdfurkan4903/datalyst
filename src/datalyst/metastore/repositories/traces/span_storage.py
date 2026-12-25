from collections.abc import Sequence
from typing import Any

from psycopg.types.json import Jsonb

from datalyst.core.models import SpanRecord
from datalyst.metastore.repositories.traces.operation_attributes import (
    CHANNEL,
    OPERATION,
    SOURCE_ID,
    SUMMARY,
    USER_ID,
)
from datalyst.metastore.repositories.traces.part import TracePart

_INSERT_SPAN = """
    INSERT INTO spans (
        trace_id, span_id, parent_span_id, name, service, status,
        status_message, started_at, duration_ms, attributes, events
    ) VALUES (
        %(trace_id)s, %(span_id)s, %(parent_span_id)s, %(name)s, %(service)s,
        %(status)s, %(status_message)s, %(started_at)s, %(duration_ms)s,
        %(attributes)s, %(events)s
    )
    ON CONFLICT (trace_id, span_id) DO NOTHING
"""
# The user or the source can be deleted before the trace is stored.
_INSERT_TRACE = """
    INSERT INTO traces (
        trace_id, operation, name, user_id, source_id, service,
        status, summary, channel, started_at, duration_ms
    )
    SELECT %(trace_id)s, %(operation)s, %(name)s,
           (SELECT id FROM users WHERE id = %(user_id)s),
           (SELECT id FROM data_sources WHERE id = %(source_id)s),
           %(service)s, %(status)s, %(summary)s, %(channel)s, %(started_at)s,
           %(duration_ms)s
    ON CONFLICT (trace_id) DO NOTHING
"""


class SpanStorage(TracePart):
    def save_spans(self, spans: Sequence[SpanRecord]) -> None:
        """Store finished spans; a span marked as an operation also creates the
        trace row that lists it."""
        if not spans:
            return
        operations = [span for span in spans if span.attributes.get(OPERATION)]
        with self._pool.connection() as conn, conn.cursor() as cursor:
            cursor.executemany(_INSERT_SPAN, [_span_row(span) for span in spans])
            if operations:
                cursor.executemany(
                    _INSERT_TRACE, [_trace_row(span) for span in operations]
                )


def _span_row(span: SpanRecord) -> dict[str, Any]:
    return {
        "trace_id": span.trace_id,
        "span_id": span.span_id,
        "parent_span_id": span.parent_span_id,
        "name": span.name,
        "service": span.service,
        "status": span.status,
        "status_message": span.status_message,
        "started_at": span.started_at,
        "duration_ms": span.duration_ms,
        "attributes": Jsonb(span.attributes),
        "events": Jsonb(span.events),
    }


def _trace_row(operation: SpanRecord) -> dict[str, Any]:
    attributes = operation.attributes
    return {
        "trace_id": operation.trace_id,
        "operation": attributes[OPERATION],
        "name": operation.name,
        "user_id": _whole_number(attributes.get(USER_ID)),
        "source_id": _whole_number(attributes.get(SOURCE_ID)),
        "service": operation.service,
        "status": "error" if operation.status == "error" else "ok",
        "summary": attributes.get(SUMMARY),
        "channel": str(attributes.get(CHANNEL) or "web"),
        "started_at": operation.started_at,
        "duration_ms": operation.duration_ms,
    }


def _whole_number(value: object) -> int | None:
    """None for anything that isn't one."""
    if value is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None
