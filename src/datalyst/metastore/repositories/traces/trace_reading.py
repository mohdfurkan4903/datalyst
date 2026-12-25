from psycopg import Connection

from datalyst.core.exceptions import NotFoundError
from datalyst.core.models import LogEntry, SpanRecord, TraceDetail, TraceSummary
from datalyst.metastore.repositories.traces.part import TracePart
from datalyst.metastore.repositories.traces.search_pattern import containing

_TRACE_COLUMNS = """
    t.trace_id, t.operation, t.name, t.user_id, t.source_id, t.service, t.status,
    t.summary, t.channel, t.started_at, t.duration_ms
"""
# Counts over a trace's spans, shown next to each trace.
_TOTALS = """
    count(s.span_id) AS spans,
    count(s.span_id) FILTER (WHERE s.attributes ? 'gen_ai.operation.name') AS llm_calls,
    coalesce(sum((s.attributes->>'gen_ai.usage.input_tokens')::bigint), 0) AS input_tokens,
    coalesce(sum((s.attributes->>'gen_ai.usage.output_tokens')::bigint), 0) AS output_tokens,
    count(s.span_id) FILTER (WHERE s.attributes ? 'db.query.text') AS queries,
    count(s.span_id) FILTER (WHERE s.status = 'error') AS errors
"""


class TraceReading(TracePart):
    def list(
        self,
        *,
        user_id: int | None = None,
        operation: str | None = None,
        status: str | None = None,
        source_id: int | None = None,
        search: str | None = None,
        channel: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[TraceSummary]:
        """The newest first."""
        with self._pool.connection() as conn:
            rows = conn.execute(
                f"""
                SELECT {_TRACE_COLUMNS}, {_TOTALS}
                FROM (
                    SELECT * FROM traces t
                    WHERE (%(user)s::bigint IS NULL OR t.user_id = %(user)s)
                      AND (%(operation)s::text IS NULL OR t.operation = %(operation)s)
                      AND (%(status)s::text IS NULL OR t.status = %(status)s)
                      AND (%(source)s::bigint IS NULL OR t.source_id = %(source)s)
                      AND (%(channel)s::text IS NULL OR t.channel = %(channel)s)
                      AND (%(search)s::text IS NULL
                           OR t.summary ILIKE %(search)s OR t.name ILIKE %(search)s)
                    ORDER BY t.started_at DESC
                    LIMIT %(limit)s OFFSET %(offset)s
                ) AS t
                LEFT JOIN spans s ON s.trace_id = t.trace_id
                GROUP BY {_TRACE_COLUMNS}
                ORDER BY t.started_at DESC
                """,
                {
                    "user": user_id,
                    "operation": operation,
                    "status": status,
                    "source": source_id,
                    "channel": channel,
                    "search": containing(search),
                    "limit": limit,
                    "offset": offset,
                },
            ).fetchall()
        return [TraceSummary(**row) for row in rows]

    def get(self, trace_id: str) -> TraceDetail:
        with self._pool.connection() as conn:
            return TraceDetail(
                trace=_summary(conn, trace_id),
                spans=_spans(conn, trace_id),
                logs=_log_lines(conn, trace_id),
            )


def _summary(conn: Connection, trace_id: str) -> TraceSummary:
    row = conn.execute(
        f"""
        SELECT {_TRACE_COLUMNS}, {_TOTALS}
        FROM traces t LEFT JOIN spans s ON s.trace_id = t.trace_id
        WHERE t.trace_id = %s
        GROUP BY {_TRACE_COLUMNS}
        """,
        (trace_id,),
    ).fetchone()
    if row is None:
        raise NotFoundError(f"Trace {trace_id} does not exist.")
    return TraceSummary(**row)


def _spans(conn: Connection, trace_id: str) -> list[SpanRecord]:
    rows = conn.execute(
        """
        SELECT trace_id, span_id, parent_span_id, name, service, status,
               status_message, started_at, duration_ms, attributes, events
        FROM spans WHERE trace_id = %s ORDER BY started_at, span_id
        """,
        (trace_id,),
    ).fetchall()
    return [SpanRecord(**row) for row in rows]


def _log_lines(conn: Connection, trace_id: str) -> list[LogEntry]:
    rows = conn.execute(
        """
        SELECT id, created_at, level, logger, message, service, trace_id, span_id
        FROM log_records WHERE trace_id = %s ORDER BY created_at, id
        """,
        (trace_id,),
    ).fetchall()
    return [LogEntry(**row) for row in rows]
