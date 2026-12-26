import psycopg

from datalyst.core.exceptions import NotFoundError
from datalyst.core.models import SourceAccess
from datalyst.metastore.repositories.choices import with_change
from datalyst.metastore.repositories.sources.lookups import (
    find_source,
    source_not_found,
)
from datalyst.metastore.repositories.sources.part import SourcePart


class SourceAccessRules(SourcePart):
    """Who may use a source: everyone, or its owner and the groups and users
    picked for it."""

    def access(self, source_id: int) -> SourceAccess:
        source = find_source(self._pool, "id", source_id)
        with self._pool.connection() as conn:
            picked = conn.execute(
                """
                SELECT ARRAY(SELECT user_id FROM source_users
                             WHERE source_id = %(id)s ORDER BY user_id) AS user_ids,
                       ARRAY(SELECT group_id FROM source_groups
                             WHERE source_id = %(id)s ORDER BY group_id) AS group_ids
                """,
                {"id": source_id},
            ).fetchone()
        return SourceAccess(open_to_all=source.open_to_all, **picked)

    def set_access(
        self,
        source_id: int,
        open_to_all: bool,
        user_ids: list[int],
        group_ids: list[int] | None = None,
        *,
        known_user_ids: list[int] | None = None,
        known_group_ids: list[int] | None = None,
    ) -> None:
        """Without ``group_ids`` (None), the groups stay as they are. With the known
        ids, those chosen before, changes made by others since then are kept."""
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
            # The update above makes other changes of this source wait.
            if known_user_ids is not None:
                user_ids = with_change(
                    _users(conn, source_id), known_user_ids, user_ids
                )
            if known_group_ids is not None and group_ids is not None:
                chosen = _groups(conn, source_id)
                group_ids = with_change(chosen, known_group_ids, group_ids)
            try:
                _share_with_users(conn, source_id, user_ids)
                if group_ids is not None:
                    _share_with_groups(conn, source_id, group_ids)
            except psycopg.errors.ForeignKeyViolation as e:
                raise NotFoundError(
                    "One of those users or groups does not exist."
                ) from e

    def usable_by(self, user_id: int) -> set[int]:
        """Sources a non-admin user may use."""
        with self._pool.connection() as conn:
            rows = conn.execute(
                """
                SELECT id FROM data_sources
                WHERE open_to_all OR owner_id = %(user)s
                UNION
                SELECT source_id FROM source_users WHERE user_id = %(user)s
                UNION
                SELECT source_id FROM source_groups
                JOIN user_group_members USING (group_id) WHERE user_id = %(user)s
                """,
                {"user": user_id},
            ).fetchall()
        return {row["id"] for row in rows}


def _users(conn: psycopg.Connection, source_id: int) -> set[int]:
    rows = conn.execute(
        "SELECT user_id FROM source_users WHERE source_id = %s", (source_id,)
    )
    return {row["user_id"] for row in rows}


def _groups(conn: psycopg.Connection, source_id: int) -> set[int]:
    rows = conn.execute(
        "SELECT group_id FROM source_groups WHERE source_id = %s", (source_id,)
    )
    return {row["group_id"] for row in rows}


def _share_with_users(
    conn: psycopg.Connection, source_id: int, user_ids: list[int]
) -> None:
    conn.execute("DELETE FROM source_users WHERE source_id = %s", (source_id,))
    without_repeats = dict.fromkeys(user_ids)
    with conn.cursor() as cursor:
        cursor.executemany(
            "INSERT INTO source_users (source_id, user_id) VALUES (%s, %s)",
            [(source_id, user_id) for user_id in without_repeats],
        )


def _share_with_groups(
    conn: psycopg.Connection, source_id: int, group_ids: list[int]
) -> None:
    conn.execute("DELETE FROM source_groups WHERE source_id = %s", (source_id,))
    without_repeats = dict.fromkeys(group_ids)
    with conn.cursor() as cursor:
        cursor.executemany(
            "INSERT INTO source_groups (source_id, group_id) VALUES (%s, %s)",
            [(source_id, group_id) for group_id in without_repeats],
        )
