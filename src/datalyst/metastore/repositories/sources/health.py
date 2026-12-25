from datalyst.core.models import SourceStatus
from datalyst.metastore.repositories.sources.part import SourcePart


class SourceHealth(SourcePart):
    """Whether each source works, and when to look at it again."""

    def set_status(
        self, source_id: int, status: SourceStatus, detail: str | None = None
    ) -> None:
        with self._pool.connection() as conn:
            conn.execute(
                """
                UPDATE data_sources
                SET status = %s, status_detail = %s, updated_at = now() WHERE id = %s
                """,
                (status.value, detail, source_id),
            )

    def mark_checked(self, source_id: int) -> None:
        with self._pool.connection() as conn:
            conn.execute(
                """
                UPDATE data_sources
                SET last_checked_at = now(), status = 'ready', status_detail = NULL,
                    updated_at = now()
                WHERE id = %s
                """,
                (source_id,),
            )

    def request_check(self, source_id: int) -> None:
        with self._pool.connection() as conn:
            conn.execute(
                "UPDATE data_sources SET next_check_at = now() WHERE id = %s",
                (source_id,),
            )

    def due_for_check(self, limit: int = 100) -> list[int]:
        """The sources to look at now. Asking also plans their next check, and
        workers that ask at the same moment get different ones."""
        with self._pool.connection() as conn:
            rows = conn.execute(
                """
                UPDATE data_sources s
                SET next_check_at = now() + make_interval(secs => s.sync_interval_seconds)
                WHERE s.id IN (
                    SELECT id FROM data_sources
                    WHERE next_check_at <= now()
                    ORDER BY next_check_at
                    FOR UPDATE SKIP LOCKED
                    LIMIT %s
                )
                RETURNING s.id
                """,
                (limit,),
            ).fetchall()
        return [row["id"] for row in rows]
