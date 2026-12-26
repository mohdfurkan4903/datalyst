import psycopg
from psycopg_pool import ConnectionPool

from datalyst.core.exceptions import ConfigurationError, NotFoundError
from datalyst.core.models import Group

SELECT_GROUPS = """
SELECT id, name,
       ARRAY(SELECT user_id FROM user_group_members
             WHERE group_id = user_groups.id ORDER BY user_id) AS user_ids,
       ARRAY(SELECT source_id FROM source_groups
             WHERE group_id = user_groups.id ORDER BY source_id) AS source_ids
FROM user_groups
"""


class GroupRepository:
    """Groups of users. Which sources a group may use is kept with the sources."""

    def __init__(self, pool: ConnectionPool) -> None:
        self._pool = pool

    def all(self) -> list[Group]:
        with self._pool.connection() as conn:
            rows = conn.execute(f"{SELECT_GROUPS} ORDER BY lower(name)").fetchall()
        return [Group(**row) for row in rows]

    def get(self, group_id: int) -> Group:
        with self._pool.connection() as conn:
            row = conn.execute(f"{SELECT_GROUPS} WHERE id = %s", (group_id,)).fetchone()
        if row is None:
            raise _group_not_found(group_id)
        return Group(**row)

    def create(self, name: str, user_ids: list[int]) -> Group:
        try:
            with self._pool.connection() as conn, conn.transaction():
                group_id = conn.execute(
                    "INSERT INTO user_groups (name) VALUES (%s) RETURNING id", (name,)
                ).fetchone()["id"]
                _replace_members(conn, group_id, user_ids)
        except psycopg.errors.UniqueViolation as e:
            raise _name_is_taken(name) from e
        return self.get(group_id)

    def update(
        self,
        group_id: int,
        name: str | None = None,
        user_ids: list[int] | None = None,
        known_user_ids: list[int] | None = None,
    ) -> Group:
        """Change what is given; None leaves it as it is. With ``known_user_ids``,
        the people chosen from, changes made by others since then are kept."""
        try:
            with self._pool.connection() as conn, conn.transaction():
                updated = conn.execute(
                    "UPDATE user_groups SET name = coalesce(%s, name) WHERE id = %s",
                    (name, group_id),
                ).rowcount
                if not updated:
                    raise _group_not_found(group_id)
                if user_ids is not None:
                    if known_user_ids is not None:
                        # The update above makes other changes of the group wait.
                        members = _members(conn, group_id)
                        user_ids = _with_change(members, known_user_ids, user_ids)
                    _replace_members(conn, group_id, user_ids)
        except psycopg.errors.UniqueViolation as e:
            raise _name_is_taken(name) from e
        return self.get(group_id)

    def delete(self, group_id: int) -> None:
        with self._pool.connection() as conn:
            deleted = conn.execute(
                "DELETE FROM user_groups WHERE id = %s", (group_id,)
            ).rowcount
        if not deleted:
            raise _group_not_found(group_id)


def _members(conn: psycopg.Connection, group_id: int) -> set[int]:
    rows = conn.execute(
        "SELECT user_id FROM user_group_members WHERE group_id = %s", (group_id,)
    ).fetchall()
    return {row["user_id"] for row in rows}


def _with_change(members: set[int], before: list[int], after: list[int]) -> list[int]:
    added, removed = set(after) - set(before), set(before) - set(after)
    return sorted((members | added) - removed)


def _replace_members(
    conn: psycopg.Connection, group_id: int, user_ids: list[int]
) -> None:
    conn.execute("DELETE FROM user_group_members WHERE group_id = %s", (group_id,))
    without_repeats = dict.fromkeys(user_ids)
    try:
        with conn.cursor() as cursor:
            cursor.executemany(
                "INSERT INTO user_group_members (group_id, user_id) VALUES (%s, %s)",
                [(group_id, user_id) for user_id in without_repeats],
            )
    except psycopg.errors.ForeignKeyViolation as e:
        raise NotFoundError("One of those users does not exist.") from e


def _group_not_found(group_id: int) -> NotFoundError:
    return NotFoundError(f"Group {group_id} does not exist.")


def _name_is_taken(name: str | None) -> ConfigurationError:
    return ConfigurationError(f"A group named '{name}' exists.")
