import json
from collections.abc import Sequence
from typing import Any

import psycopg
from psycopg_pool import ConnectionPool

from datalyst.connectors.connection import ConnectionSettings
from datalyst.core.exceptions import ConfigurationError, NotFoundError
from datalyst.core.models import DataSourceInfo, LLMDataPolicy, SourceStatus
from datalyst.core.names import personal_name
from datalyst.security.secrets import SecretBox

_COLUMNS = """
id, name, kind, owner_id, include_schemas, llm_data_policy, open_to_all,
sync_interval_seconds, catalog_version, status, status_detail, last_synced_at,
last_checked_at, next_check_at, created_at
"""


# With a user's id: held while their sources are counted and one is added, so
# uploads sent at the same moment can't all pass the check.
OWNER_LOCK = 721_042


def _check_room(conn: psycopg.Connection, owner_id: int, most: int) -> None:
    conn.execute("SELECT pg_advisory_xact_lock(%s, %s)", (OWNER_LOCK, owner_id))
    owned = conn.execute(
        "SELECT count(*) AS n FROM data_sources WHERE owner_id = %s AND name <> %s",
        (owner_id, personal_name(owner_id)),
    ).fetchone()["n"]
    if owned >= most:
        raise ConfigurationError(
            f"You can have up to {most} uploaded sources. "
            "Delete one, or add more files to an existing source."
        )


class SourceRepository:
    """Data sources. Their addresses and connection options hold passwords and
    keys, so both are encrypted with ``secrets`` on the way in."""

    def __init__(self, pool: ConnectionPool, secrets: SecretBox | None = None) -> None:
        self._pool = pool
        self._secrets = secrets or SecretBox()

    def create(
        self,
        name: str,
        kind: str,
        connection: ConnectionSettings | str,
        *,
        include_schemas: list[str] | None = None,
        llm_data_policy: LLMDataPolicy = LLMDataPolicy.ROWS,
        sync_interval_seconds: int = 300,
        owner_id: int | None = None,
        open_to_all: bool = True,
        max_owned: int | None = None,
    ) -> DataSourceInfo:
        """Add a source. A private one (not open to all) is usable by its owner.
        ``max_owned`` is how many the owner may have, besides the one for files
        attached in chats."""
        if isinstance(connection, str):
            connection = ConnectionSettings(url=connection)
        url, options = self._sealed(connection)
        try:
            with self._pool.connection() as conn, conn.transaction():
                if owner_id is not None and max_owned is not None:
                    _check_room(conn, owner_id, max_owned)
                row = conn.execute(
                    f"""
                    INSERT INTO data_sources (
                        name, kind, connection_url, connection_options,
                        include_schemas, llm_data_policy, sync_interval_seconds,
                        owner_id, open_to_all
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                    RETURNING {_COLUMNS}
                    """,
                    (
                        name,
                        kind,
                        url,
                        options,
                        include_schemas or [],
                        llm_data_policy.value,
                        sync_interval_seconds,
                        owner_id,
                        open_to_all,
                    ),
                ).fetchone()
                if owner_id is not None and not open_to_all:
                    conn.execute(
                        "INSERT INTO source_users (source_id, user_id) VALUES (%s, %s)",
                        (row["id"], owner_id),
                    )
        except psycopg.errors.UniqueViolation as e:
            raise ConfigurationError(f"A data source named '{name}' exists.") from e
        except psycopg.errors.CheckViolation as e:
            raise ConfigurationError(
                "Invalid data source name: use lowercase letters, digits, '-' and "
                "'_' (up to 63 characters), starting with a letter or digit."
            ) from e
        return DataSourceInfo(**row)

    def check_room(self, owner_id: int, most: int) -> None:
        """Refuse when a user already has as many sources as they may."""
        with self._pool.connection() as conn:
            _check_room(conn, owner_id, most)

    def all(self) -> list[DataSourceInfo]:
        with self._pool.connection() as conn:
            rows = conn.execute(
                f"SELECT {_COLUMNS} FROM data_sources ORDER BY name"
            ).fetchall()
        return [DataSourceInfo(**row) for row in rows]

    def owned_by(self, user_id: int, kinds: Sequence[str]) -> list[DataSourceInfo]:
        with self._pool.connection() as conn:
            rows = conn.execute(
                f"""
                SELECT {_COLUMNS} FROM data_sources
                WHERE owner_id = %s AND kind = ANY(%s)
                ORDER BY name
                """,
                (user_id, list(kinds)),
            ).fetchall()
        return [DataSourceInfo(**row) for row in rows]

    def get(self, source_id: int) -> DataSourceInfo:
        return self._one("id = %s", source_id)

    def get_by_name(self, name: str) -> DataSourceInfo:
        return self._one("name = %s", name)

    def connection_url(self, source_id: int) -> str:
        return self.connection(source_id).url

    def connection(self, source_id: int) -> ConnectionSettings:
        """The full connection, secrets decrypted: for connecting, never for
        showing (see ``connectors.connection.describe``)."""
        with self._pool.connection() as conn:
            row = conn.execute(
                "SELECT connection_url, connection_options FROM data_sources "
                "WHERE id = %s",
                (source_id,),
            ).fetchone()
        if row is None:
            raise NotFoundError(f"Data source {source_id} does not exist.")
        options = row["connection_options"]
        return ConnectionSettings.from_parts(
            self._secrets.decrypt(row["connection_url"]),
            json.loads(self._secrets.decrypt(options)) if options else None,
        )

    def update(self, source_id: int, **fields: Any) -> DataSourceInfo:
        allowed = {"include_schemas", "llm_data_policy", "sync_interval_seconds"}
        unknown = set(fields) - allowed
        if unknown:
            raise ConfigurationError(f"Cannot update: {', '.join(sorted(unknown))}")
        values = {
            key: value.value if isinstance(value, LLMDataPolicy) else value
            for key, value in fields.items()
        }
        if not values:
            return self.get(source_id)
        assignments = ", ".join(f"{key} = %({key})s" for key in values)
        with self._pool.connection() as conn:
            row = conn.execute(
                f"""
                UPDATE data_sources SET {assignments}, updated_at = now()
                WHERE id = %(id)s RETURNING {_COLUMNS}
                """,
                {**values, "id": source_id},
            ).fetchone()
        if row is None:
            raise NotFoundError(f"Data source {source_id} does not exist.")
        return DataSourceInfo(**row)

    def set_connection_url(self, source_id: int, connection_url: str) -> None:
        """Change only the address, keeping TLS, SSH and cloud settings."""
        current = self.connection(source_id)
        self.set_connection(
            source_id, current.model_copy(update={"url": connection_url})
        )

    def set_connection(self, source_id: int, connection: ConnectionSettings) -> None:
        url, options = self._sealed(connection)
        with self._pool.connection() as conn:
            updated = conn.execute(
                """
                UPDATE data_sources
                SET connection_url = %s, connection_options = %s, updated_at = now()
                WHERE id = %s
                """,
                (url, options, source_id),
            ).rowcount
        if not updated:
            raise NotFoundError(f"Data source {source_id} does not exist.")

    def reencrypt(self) -> int:
        """Encrypt what was stored before a key was set, or with an old key.
        Returns how many sources were rewritten."""
        if not self._secrets.enabled:
            return 0
        rewritten = 0
        with self._pool.connection() as conn, conn.transaction():
            rows = conn.execute(
                "SELECT id, connection_url, connection_options FROM data_sources "
                "FOR UPDATE"
            ).fetchall()
            for row in rows:
                url, options = row["connection_url"], row["connection_options"]
                if not self._secrets.needs_rewrite(url) and not (
                    options and self._secrets.needs_rewrite(options)
                ):
                    continue
                conn.execute(
                    "UPDATE data_sources SET connection_url = %s, "
                    "connection_options = %s WHERE id = %s",
                    (
                        self._secrets.rewrite(url),
                        self._secrets.rewrite(options) if options else None,
                        row["id"],
                    ),
                )
                rewritten += 1
        return rewritten

    def _sealed(self, connection: ConnectionSettings) -> tuple[str, str | None]:
        options = connection.options()
        return (
            self._secrets.encrypt(connection.url),
            self._secrets.encrypt(json.dumps(options)) if options else None,
        )

    def access(self, source_id: int) -> tuple[bool, list[int]]:
        """Whether every user may use the source, and the users picked otherwise."""
        info = self.get(source_id)
        with self._pool.connection() as conn:
            rows = conn.execute(
                "SELECT user_id FROM source_users WHERE source_id = %s ORDER BY user_id",
                (source_id,),
            ).fetchall()
        return info.open_to_all, [row["user_id"] for row in rows]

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
                raise NotFoundError(f"Data source {source_id} does not exist.")
            conn.execute("DELETE FROM source_users WHERE source_id = %s", (source_id,))
            try:
                with conn.cursor() as cur:
                    cur.executemany(
                        "INSERT INTO source_users (source_id, user_id) VALUES (%s, %s)",
                        [(source_id, user_id) for user_id in dict.fromkeys(user_ids)],
                    )
            except psycopg.errors.ForeignKeyViolation as e:
                raise NotFoundError("One of those users does not exist.") from e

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

    def due_for_check(self, limit: int = 100) -> list[int]:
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

    def request_check(self, source_id: int) -> None:
        with self._pool.connection() as conn:
            conn.execute(
                "UPDATE data_sources SET next_check_at = now() WHERE id = %s",
                (source_id,),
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

    def delete(self, source_id: int) -> None:
        with self._pool.connection() as conn:
            deleted = conn.execute(
                "DELETE FROM data_sources WHERE id = %s", (source_id,)
            ).rowcount
        if not deleted:
            raise NotFoundError(f"Data source {source_id} does not exist.")

    def _one(self, condition: str, value: object) -> DataSourceInfo:
        with self._pool.connection() as conn:
            row = conn.execute(
                f"SELECT {_COLUMNS} FROM data_sources WHERE {condition}", (value,)
            ).fetchone()
        if row is None:
            raise NotFoundError(f"Data source '{value}' does not exist.")
        return DataSourceInfo(**row)
