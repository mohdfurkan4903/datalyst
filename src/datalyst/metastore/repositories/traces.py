from collections.abc import Sequence
from datetime import timedelta

from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool

from datalyst.core.exceptions import NotFoundError
from datalyst.core.models import LogEntry, SpanRecord, TraceDetail, TraceSummary

# Span attributes that mark the span describing a whole operation.
OPERATION = "datalyst.operation"
USER_ID = "datalyst.user_id"
SOURCE_ID = "datalyst.source_id"
SUMMARY = "datalyst.summary"
CHANNEL = "datalyst.channel"

LEVELS = ("DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL")

# Counts over a trace's spans, shown next to each trace.
_TOTALS = """
    count(s.span_id) AS spans,
    count(s.span_id) FILTER (WHERE s.attributes ? 'gen_ai.operation.name') AS llm_calls,
    coalesce(sum((s.attributes->>'gen_ai.usage.input_tokens')::bigint), 0) AS input_tokens,
    coalesce(sum((s.attributes->>'gen_ai.usage.output_tokens')::bigint), 0) AS output_tokens,
    count(s.span_id) FILTER (WHERE s.attributes ? 'db.query.text') AS queries,
    count(s.span_id) FILTER (WHERE s.status = 'error') AS errors
"""
_TRACE_COLUMNS = """
    t.trace_id, t.operation, t.name, t.user_id, t.source_id, t.service, t.status,
    t.summary, t.channel, t.started_at, t.duration_ms
"""


class TraceRepository:
    def __init__(self, pool: ConnectionPool) -> None:
        self._pool = pool

    def save_spans(self, spans: Sequence[SpanRecord]) -> None:
        """Store finished spans; a span marked as an operation also creates the
        trace row that lists it."""
        if not spans:
            return
        with self._pool.connection() as conn, conn.cursor() as cur:
            cur.executemany(
                """
                INSERT INTO spans (
                    trace_id, span_id, parent_span_id, name, service, status,
                    status_message, started_at, duration_ms, attributes, events
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (trace_id, span_id) DO NOTHING
                """,
                [
                    (
                        s.trace_id,
                        s.span_id,
                        s.parent_span_id,
                        _clean(s.name),
                        s.service,
                        s.status,
                        _clean(s.status_message),
                        s.started_at,
                        s.duration_ms,
                        Jsonb(_clean(s.attributes)),
                        Jsonb(_clean(s.events)),
                    )
                    for s in spans
                ],
            )
            operations = [s for s in spans if s.attributes.get(OPERATION)]
            if operations:
                cur.executemany(
                    """
                    INSERT INTO traces (
                        trace_id, operation, name, user_id, source_id, service,
                        status, summary, channel, started_at, duration_ms
                    )
                    SELECT %s, %s, %s,
                           (SELECT id FROM users WHERE id = %s),
                           (SELECT id FROM data_sources WHERE id = %s),
                           %s, %s, %s, %s, %s, %s
                    ON CONFLICT (trace_id) DO NOTHING
                    """,
                    [
                        (
                            s.trace_id,
                            s.attributes[OPERATION],
                            s.name,
                            _int(s.attributes.get(USER_ID)),
                            _int(s.attributes.get(SOURCE_ID)),
                            s.service,
                            "error" if s.status == "error" else "ok",
                            s.attributes.get(SUMMARY),
                            str(s.attributes.get(CHANNEL) or "web"),
                            s.started_at,
                            s.duration_ms,
                        )
                        for s in operations
                    ],
                )

    def save_logs(self, logs: Sequence[LogEntry]) -> None:
        if not logs:
            return
        with self._pool.connection() as conn, conn.cursor() as cur:
            cur.executemany(
                """
                INSERT INTO log_records (
                    created_at, level, logger, message, service, trace_id, span_id
                ) VALUES (%s, %s, %s, %s, %s, %s, %s)
                """,
                [
                    (
                        r.created_at,
                        r.level,
                        r.logger,
                        _clean(r.message),
                        r.service,
                        r.trace_id,
                        r.span_id,
                    )
                    for r in logs
                ],
            )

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
                    "search": f"%{_escape_like(search)}%" if search else None,
                    "limit": limit,
                    "offset": offset,
                },
            ).fetchall()
        return [TraceSummary(**row) for row in rows]

    def get(self, trace_id: str) -> TraceDetail:
        with self._pool.connection() as conn:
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
            spans = conn.execute(
                """
                SELECT trace_id, span_id, parent_span_id, name, service, status,
                       status_message, started_at, duration_ms, attributes, events
                FROM spans WHERE trace_id = %s ORDER BY started_at, span_id
                """,
                (trace_id,),
            ).fetchall()
            logs = conn.execute(
                """
                SELECT id, created_at, level, logger, message, service, trace_id, span_id
                FROM log_records WHERE trace_id = %s ORDER BY created_at, id
                """,
                (trace_id,),
            ).fetchall()
        return TraceDetail(
            trace=TraceSummary(**row),
            spans=[SpanRecord(**s) for s in spans],
            logs=[LogEntry(**r) for r in logs],
        )

    def logs(
        self,
        *,
        min_level: str = "INFO",
        service: str | None = None,
        search: str | None = None,
        limit: int = 200,
        offset: int = 0,
    ) -> "list[LogEntry]":
        levels = list(LEVELS[LEVELS.index(min_level.upper()) :])
        with self._pool.connection() as conn:
            rows = conn.execute(
                """
                SELECT id, created_at, level, logger, message, service, trace_id, span_id
                FROM log_records
                WHERE level = ANY(%(levels)s)
                  AND (%(service)s::text IS NULL OR service = %(service)s)
                  AND (%(search)s::text IS NULL OR message ILIKE %(search)s)
                ORDER BY created_at DESC, id DESC
                LIMIT %(limit)s OFFSET %(offset)s
                """,
                {
                    "levels": levels,
                    "service": service,
                    "search": f"%{_escape_like(search)}%" if search else None,
                    "limit": limit,
                    "offset": offset,
                },
            ).fetchall()
        return [LogEntry(**row) for row in rows]

    def purge(self, older_than: timedelta) -> int:
        """Delete traces, spans and log lines older than ``older_than``."""
        with self._pool.connection() as conn:
            removed = conn.execute(
                "DELETE FROM traces WHERE started_at < now() - %s", (older_than,)
            ).rowcount
            conn.execute(
                "DELETE FROM spans WHERE started_at < now() - %s", (older_than,)
            )
            conn.execute(
                "DELETE FROM log_records WHERE created_at < now() - %s", (older_than,)
            )
        return removed


def _int(value: object) -> int | None:
    try:
        return int(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def _escape_like(text: str) -> str:
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _clean(value):
    """Postgres text and jsonb can't hold NUL characters, which can turn up in
    logged values (driver messages, binary data shown as text): drop them."""
    if isinstance(value, str):
        return value.replace("\x00", "")
    if isinstance(value, dict):
        return {_clean(k): _clean(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [_clean(v) for v in value]
    return value
