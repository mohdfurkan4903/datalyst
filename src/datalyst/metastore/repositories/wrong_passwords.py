from datetime import timedelta

from psycopg_pool import ConnectionPool


class WrongPasswordRepository:
    """Counts them for an account, and for each address they came from."""

    def __init__(self, pool: ConnectionPool) -> None:
        self._pool = pool

    def is_locked(self, user_id: int, address: str) -> bool:
        """Whether the account is locked, for everyone or for this address."""
        with self._pool.connection() as conn:
            row = conn.execute(
                """
                SELECT 1 FROM users WHERE id = %(user)s AND locked_until > now()
                UNION ALL
                SELECT 1 FROM wrong_passwords
                WHERE user_id = %(user)s AND address = %(address)s
                  AND locked_until > now()
                """,
                {"user": user_id, "address": address},
            ).fetchone()
        return row is not None

    def add(
        self,
        user_id: int,
        address: str,
        *,
        most_from_address: int,
        most: int,
        lock_for: timedelta,
    ) -> None:
        """Counts one, and locks the address or the account at its limit."""
        with self._pool.connection() as conn, conn.transaction():
            conn.execute(
                "DELETE FROM wrong_passwords"
                " WHERE user_id = %s AND updated_at < now() - interval '1 day'",
                (user_id,),
            )
            conn.execute(
                """
                INSERT INTO wrong_passwords AS known (user_id, address, tries)
                VALUES (%(user)s, %(address)s, 1)
                ON CONFLICT (user_id, address) DO UPDATE SET
                    tries = CASE WHEN known.tries + 1 >= %(most)s
                                 THEN 0 ELSE known.tries + 1 END,
                    locked_until = CASE WHEN known.tries + 1 >= %(most)s
                                        THEN now() + %(lock)s
                                        ELSE known.locked_until END,
                    updated_at = now()
                """,
                {
                    "user": user_id,
                    "address": address,
                    "most": most_from_address,
                    "lock": lock_for,
                },
            )
            conn.execute(
                """
                UPDATE users SET
                    failed_logins = CASE WHEN failed_logins + 1 >= %(most)s
                                         THEN 0 ELSE failed_logins + 1 END,
                    locked_until = CASE WHEN failed_logins + 1 >= %(most)s
                                        THEN now() + %(lock)s ELSE locked_until END
                WHERE id = %(user)s
                """,
                {"user": user_id, "most": most, "lock": lock_for},
            )

    def forget(self, user_id: int, address: str) -> None:
        """After the right password from there."""
        with self._pool.connection() as conn:
            conn.execute(
                "DELETE FROM wrong_passwords WHERE user_id = %s AND address = %s",
                (user_id, address),
            )
