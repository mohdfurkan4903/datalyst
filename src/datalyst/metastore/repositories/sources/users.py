import psycopg

from datalyst.core.exceptions import NotFoundError
from datalyst.metastore.repositories.sources.lookups import (
    find_source,
    source_not_found,
)
from datalyst.metastore.repositories.sources.part import SourcePart


class SourceUsers(SourcePart):
    """Who may use a source: everyone, or the users picked for it."""

    def access(self, source_id: int) -> tuple[bool, list[int]]:
        """Whether every user may use the source, and the users picked otherwise."""
        source = find_source(self._pool, "id", source_id)
        with self._pool.connection() as conn:
            rows = conn.execute(
                "SELECT user_id FROM source_users WHERE source_id = %s ORDER BY user_id",
                (source_id,),
            ).fetchall()
        return source.open_to_all, [row["user_id"] for row in rows]

    def set_access(
        self, source_id: int, open_to_all: bool, user_ids: list[int]
    ) -> None:
        with self._pool.connection() as conn, conn.transaction():
            updated = conn.execute(
                """
                UPDATE data_sources SET open_to_all = %s, updated_at = now()
                WHERE id = %s
                """,
                (open_to_all, source_id),
            ).rowcount
            if not updated:
                raise source_not_found(source_id)
            _replace_users(conn, source_id, user_ids)

    def usable_by(self, user_id: int) -> set[int]:
        """Sources a non-admin user may use."""
        with self._pool.connection() as conn:
            rows = conn.execute(
                """
                SELECT id FROM data_sources WHERE open_to_all
                UNION
                SELECT source_id FROM source_users WHERE user_id = %s
                """,
                (user_id,),
            ).fetchall()
        return {row["id"] for row in rows}


def _replace_users(
    conn: psycopg.Connection, source_id: int, user_ids: list[int]
) -> None:
    conn.execute("DELETE FROM source_users WHERE source_id = %s", (source_id,))
    without_repeats = dict.fromkeys(user_ids)
    try:
        with conn.cursor() as cursor:
            cursor.executemany(
                "INSERT INTO source_users (source_id, user_id) VALUES (%s, %s)",
                [(source_id, user_id) for user_id in without_repeats],
            )
    except psycopg.errors.ForeignKeyViolation as e:
        raise NotFoundError("One of those users does not exist.") from e
