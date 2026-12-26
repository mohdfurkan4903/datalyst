from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timedelta

import psycopg
from psycopg_pool import ConnectionPool

from datalyst.core.exceptions import ConfigurationError, NotFoundError
from datalyst.core.models import Role, User

SETUP_LOCK = 7_210_418_001
ADMINS_LOCK = 7_210_418_002
_COLUMNS = "id, email, name, role, active, token_version, created_at, last_login_at"


class UserRepository:
    def __init__(self, pool: ConnectionPool) -> None:
        self._pool = pool

    def create(
        self, email: str, password_hash: str, name: str = "", role: Role = Role.ANALYST
    ) -> User:
        with _refusing_a_used_email(email), self._pool.connection() as conn:
            row = conn.execute(
                f"""
                INSERT INTO users (email, name, password_hash, role)
                VALUES (%s, %s, %s, %s) RETURNING {_COLUMNS}
                """,
                (email.strip(), name.strip(), password_hash, role.value),
            ).fetchone()
        return User(**row)

    def exist(self) -> bool:
        with self._pool.connection() as conn:
            return conn.execute(
                "SELECT EXISTS (SELECT 1 FROM users) AS found"
            ).fetchone()["found"]

    def create_first_admin(
        self, email: str, password_hash: str, name: str = ""
    ) -> User:
        """Create the first admin; fails once any user exists, even under a race."""
        with self._pool.connection() as conn, conn.transaction():
            conn.execute("SELECT pg_advisory_xact_lock(%s)", (SETUP_LOCK,))
            if conn.execute("SELECT EXISTS (SELECT 1 FROM users) AS found").fetchone()[
                "found"
            ]:
                raise ConfigurationError("Datalyst is already set up; sign in instead.")
            row = conn.execute(
                f"""
                INSERT INTO users (email, name, password_hash, role)
                VALUES (%s, %s, %s, 'admin') RETURNING {_COLUMNS}
                """,
                (email.strip(), name.strip(), password_hash),
            ).fetchone()
        return User(**row)

    def get(self, user_id: int) -> User:
        return self._one("id = %s", user_id)

    def get_by_email(self, email: str) -> User:
        return self._one("lower(email) = lower(%s)", email.strip())

    def credentials(self, email: str) -> tuple[User, str] | None:
        with self._pool.connection() as conn:
            row = conn.execute(
                f"SELECT {_COLUMNS}, password_hash FROM users WHERE lower(email) = lower(%s)",
                (email.strip(),),
            ).fetchone()
        if row is None:
            return None
        password_hash = row.pop("password_hash")
        return User(**row), password_hash

    def all(self) -> list[User]:
        with self._pool.connection() as conn:
            rows = conn.execute(
                f"SELECT {_COLUMNS} FROM users ORDER BY lower(email)"
            ).fetchall()
        return [User(**row) for row in rows]

    def update(
        self,
        user_id: int,
        *,
        email: str | None = None,
        name: str | None = None,
        role: Role | None = None,
        active: bool | None = None,
    ) -> User:
        """Refuses to block the last active admin, or to make them a user."""
        with (
            _refusing_a_used_email(email),
            self._pool.connection() as conn,
            _keeping_an_admin(conn, user_id),
        ):
            row = conn.execute(
                f"""
                UPDATE users
                SET email = coalesce(%(email)s, email),
                    name = coalesce(%(name)s, name),
                    role = coalesce(%(role)s, role),
                    active = coalesce(%(active)s, active),
                    token_version = token_version
                        + CASE WHEN %(role)s IS NOT NULL AND %(role)s <> role
                                    OR %(active)s IS NOT NULL AND %(active)s <> active
                               THEN 1 ELSE 0 END
                WHERE id = %(id)s RETURNING {_COLUMNS}
                """,
                {
                    "email": email.strip() if email else None,
                    "name": name.strip() if name is not None else None,
                    "role": role.value if role else None,
                    "active": active,
                    "id": user_id,
                },
            ).fetchone()
        if row is None:
            raise NotFoundError(f"User {user_id} does not exist.")
        return User(**row)

    def set_password(self, user_id: int, password_hash: str) -> None:
        with self._pool.connection() as conn:
            updated = conn.execute(
                """
                UPDATE users SET password_hash = %s, token_version = token_version + 1,
                       failed_logins = 0, locked_until = NULL
                WHERE id = %s
                """,
                (password_hash, user_id),
            ).rowcount
        if not updated:
            raise NotFoundError(f"User {user_id} does not exist.")

    def locked_until(self, user_id: int) -> datetime | None:
        """When the account unlocks, if it is locked after failed sign-ins."""
        with self._pool.connection() as conn:
            row = conn.execute(
                "SELECT locked_until FROM users WHERE id = %s AND locked_until > now()",
                (user_id,),
            ).fetchone()
        return row["locked_until"] if row else None

    def record_failed_login(
        self, user_id: int, max_failures: int, lock_for: timedelta
    ) -> None:
        """Count a wrong password; lock the account after ``max_failures``."""
        with self._pool.connection() as conn:
            conn.execute(
                """
                UPDATE users SET
                    failed_logins = CASE WHEN failed_logins + 1 >= %(max)s
                                         THEN 0 ELSE failed_logins + 1 END,
                    locked_until = CASE WHEN failed_logins + 1 >= %(max)s
                                        THEN now() + %(lock)s ELSE locked_until END
                WHERE id = %(id)s
                """,
                {"id": user_id, "max": max_failures, "lock": lock_for},
            )

    def record_login(self, user_id: int, password_hash: str | None = None) -> None:
        with self._pool.connection() as conn:
            conn.execute(
                """
                UPDATE users SET last_login_at = now(),
                       failed_logins = 0, locked_until = NULL,
                       password_hash = coalesce(%s, password_hash)
                WHERE id = %s
                """,
                (password_hash, user_id),
            )

    def delete(self, user_id: int) -> None:
        """Refuses to delete the last active admin."""
        with self._pool.connection() as conn, _keeping_an_admin(conn, user_id):
            deleted = conn.execute(
                "DELETE FROM users WHERE id = %s", (user_id,)
            ).rowcount
        if not deleted:
            raise NotFoundError(f"User {user_id} does not exist.")

    def _one(self, condition: str, value: object) -> User:
        with self._pool.connection() as conn:
            row = conn.execute(
                f"SELECT {_COLUMNS} FROM users WHERE {condition}", (value,)
            ).fetchone()
        if row is None:
            raise NotFoundError(f"User '{value}' does not exist.")
        return User(**row)


@contextmanager
def _refusing_a_used_email(email: str | None) -> Iterator[None]:
    try:
        yield
    except psycopg.errors.UniqueViolation as e:
        raise ConfigurationError(f"A user with email {email} exists.") from e


@contextmanager
def _keeping_an_admin(conn: psycopg.Connection, user_id: int) -> Iterator[None]:
    """Takes back a change to this user that leaves no active admin. Such changes wait
    for each other: two admins who demote each other would both see one left."""
    with conn.transaction():
        conn.execute("SELECT pg_advisory_xact_lock(%s)", (ADMINS_LOCK,))
        was_admin = user_id in _active_admins(conn)
        yield
        if was_admin and not _active_admins(conn):
            raise ConfigurationError("Keep at least one active admin.")


def _active_admins(conn: psycopg.Connection) -> set[int]:
    rows = conn.execute("SELECT id FROM users WHERE role = 'admin' AND active")
    return {row["id"] for row in rows}
