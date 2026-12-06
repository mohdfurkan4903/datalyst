import hashlib
from datetime import datetime

from psycopg_pool import ConnectionPool

from datalyst.core.exceptions import ConfigurationError, NotFoundError
from datalyst.core.models import AccessToken

_COLUMNS = """
t.id, t.user_id, u.email AS user_email, t.name, t.prefix, t.created_at,
t.expires_at, t.last_used_at
"""


def token_hash(secret: str) -> str:
    """Tokens are long random strings, so a plain SHA-256 is enough to keep
    them unusable if the metastore leaks; it also allows a direct lookup."""
    return hashlib.sha256(secret.encode()).hexdigest()


class AccessTokenRepository:
    def __init__(self, pool: ConnectionPool) -> None:
        self._pool = pool

    def create(
        self,
        user_id: int,
        name: str,
        secret: str,
        prefix: str,
        expires_at: datetime,
        limit: int,
    ) -> AccessToken:
        """Store a new token, refusing it once the user holds ``limit`` live ones."""
        with self._pool.connection() as conn, conn.transaction():
            # Lock the user's row so two requests cannot both pass the limit.
            if not conn.execute(
                "SELECT id FROM users WHERE id = %s FOR UPDATE", (user_id,)
            ).fetchone():
                raise NotFoundError(f"User {user_id} does not exist.")
            held = conn.execute(
                "SELECT count(*) AS n FROM access_tokens "
                "WHERE user_id = %s AND expires_at > now()",
                (user_id,),
            ).fetchone()["n"]
            if held >= limit:
                raise ConfigurationError(
                    f"You already have {held} access tokens; delete one you no "
                    "longer use first."
                )
            row = conn.execute(
                """
                INSERT INTO access_tokens (user_id, name, token_hash, prefix, expires_at)
                VALUES (%s, %s, %s, %s, %s) RETURNING id
                """,
                (user_id, name, token_hash(secret), prefix, expires_at),
            ).fetchone()
        return self.get(row["id"])

    def get(self, token_id: int) -> AccessToken:
        with self._pool.connection() as conn:
            row = conn.execute(
                f"""
                SELECT {_COLUMNS} FROM access_tokens t JOIN users u ON u.id = t.user_id
                WHERE t.id = %s
                """,
                (token_id,),
            ).fetchone()
        if row is None:
            raise NotFoundError(f"Access token {token_id} does not exist.")
        return AccessToken(**row)

    def find(self, secret: str) -> AccessToken | None:
        with self._pool.connection() as conn:
            row = conn.execute(
                f"""
                SELECT {_COLUMNS} FROM access_tokens t JOIN users u ON u.id = t.user_id
                WHERE t.token_hash = %s
                """,
                (token_hash(secret),),
            ).fetchone()
        return AccessToken(**row) if row else None

    def list(self, user_id: int | None = None) -> "list[AccessToken]":
        """A user's tokens, or everyone's when ``user_id`` is None; newest first."""
        with self._pool.connection() as conn:
            rows = conn.execute(
                f"""
                SELECT {_COLUMNS} FROM access_tokens t JOIN users u ON u.id = t.user_id
                WHERE %(user)s::bigint IS NULL OR t.user_id = %(user)s
                ORDER BY t.created_at DESC, t.id DESC
                """,
                {"user": user_id},
            ).fetchall()
        return [AccessToken(**row) for row in rows]

    def touch(self, token_id: int) -> None:
        """Note that a token was used; at most once a minute to spare writes."""
        with self._pool.connection() as conn:
            conn.execute(
                """
                UPDATE access_tokens SET last_used_at = now()
                WHERE id = %s AND (
                    last_used_at IS NULL OR last_used_at < now() - interval '1 minute'
                )
                """,
                (token_id,),
            )

    def delete(self, token_id: int) -> None:
        with self._pool.connection() as conn:
            deleted = conn.execute(
                "DELETE FROM access_tokens WHERE id = %s", (token_id,)
            ).rowcount
        if not deleted:
            raise NotFoundError(f"Access token {token_id} does not exist.")

    def purge_expired(self, older_than_days: int = 30) -> int:
        """Forget tokens that expired more than ``older_than_days`` ago."""
        with self._pool.connection() as conn:
            return conn.execute(
                "DELETE FROM access_tokens "
                "WHERE expires_at < now() - make_interval(days => %s)",
                (older_than_days,),
            ).rowcount
