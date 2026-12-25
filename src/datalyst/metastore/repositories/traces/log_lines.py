from collections.abc import Sequence

from datalyst.core.models import LogEntry
from datalyst.metastore.repositories.traces.part import TracePart
from datalyst.metastore.repositories.traces.search_pattern import containing

LEVELS = ("DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL")


class LogLines(TracePart):
    def save_logs(self, lines: Sequence[LogEntry]) -> None:
        if not lines:
            return
        with self._pool.connection() as conn, conn.cursor() as cursor:
            cursor.executemany(
                """
                INSERT INTO log_records (
                    created_at, level, logger, message, service, trace_id, span_id
                ) VALUES (%s, %s, %s, %s, %s, %s, %s)
                """,
                [
                    (
                        line.created_at,
                        line.level,
                        line.logger,
                        line.message,
                        line.service,
                        line.trace_id,
                        line.span_id,
                    )
                    for line in lines
                ],
            )

    def logs(
        self,
        *,
        min_level: str = "INFO",
        service: str | None = None,
        search: str | None = None,
        limit: int = 200,
        offset: int = 0,
    ) -> list[LogEntry]:
        """The newest first."""
        levels = LEVELS[LEVELS.index(min_level.upper()) :]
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
                    "levels": list(levels),
                    "service": service,
                    "search": containing(search),
                    "limit": limit,
                    "offset": offset,
                },
            ).fetchall()
        return [LogEntry(**row) for row in rows]
