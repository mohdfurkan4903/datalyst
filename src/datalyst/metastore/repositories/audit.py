from psycopg_pool import ConnectionPool

from datalyst.core.models import AuditEntry


class AuditRepository:
    """What people changed, newest first. Entries are only ever added."""

    def __init__(self, pool: ConnectionPool) -> None:
        self._pool = pool

    def add(
        self,
        person: str,
        action: str,
        target: str = "",
        details: str = "",
        reference: str | None = None,
    ) -> None:
        with self._pool.connection() as conn:
            conn.execute(
                "INSERT INTO audit_log (person, action, target, details, reference)"
                " VALUES (%s, %s, %s, %s, %s)",
                (person, action, target, details, reference),
            )

    def page(
        self, *, search: str | None = None, before: int | None = None, limit: int = 100
    ) -> list[AuditEntry]:
        """Those with ``search`` anywhere in them, older than the entry ``before``."""
        with self._pool.connection() as conn:
            rows = conn.execute(
                """
                SELECT * FROM audit_log
                WHERE (%(before)s::bigint IS NULL OR id < %(before)s)
                  AND (%(search)s::text IS NULL OR strpos(
                      lower(concat_ws(' ', person, action, target, details)),
                      lower(%(search)s)
                  ) > 0)
                ORDER BY id DESC LIMIT %(limit)s
                """,
                {"before": before, "search": search, "limit": limit},
            ).fetchall()
        return [AuditEntry(**row) for row in rows]
