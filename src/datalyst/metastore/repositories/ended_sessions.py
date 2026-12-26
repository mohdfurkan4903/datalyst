import hashlib
from datetime import datetime

from psycopg_pool import ConnectionPool


class EndedSessionRepository:
    """Sign-ins that someone ended by signing out."""

    def __init__(self, pool: ConnectionPool) -> None:
        self._pool = pool

    def add(self, token: str, expires_at: datetime) -> None:
        with self._pool.connection() as conn:
            conn.execute("DELETE FROM ended_sessions WHERE expires_at < now()")
            conn.execute(
                "INSERT INTO ended_sessions (token_hash, expires_at) VALUES (%s, %s)"
                " ON CONFLICT DO NOTHING",
                (_hash(token), expires_at),
            )

    def has(self, token: str) -> bool:
        with self._pool.connection() as conn:
            row = conn.execute(
                "SELECT 1 FROM ended_sessions WHERE token_hash = %s", (_hash(token),)
            ).fetchone()
        return row is not None


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()
