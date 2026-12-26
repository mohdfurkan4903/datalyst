import psycopg

from datalyst.core.exceptions import NotFoundError
from datalyst.core.models import AppConnection
from datalyst.metastore.repositories.oauth.part import OAuthPart

SELECT_CONNECTIONS = """
SELECT c.id, c.client_id, a.name AS app_name, a.redirect_uris,
       c.redirect_uri, c.user_id,
       u.email AS user_email, c.user_version, c.created_at, c.expires_at,
       c.last_used_at
FROM oauth_connections c
JOIN oauth_clients a ON a.id = c.client_id
JOIN users u ON u.id = c.user_id
"""


class Connections(OAuthPart):
    """The apps that users approved. Deleting a connection deletes its tokens."""

    def connections(self, user_id: int | None = None) -> list[AppConnection]:
        """A user's connected apps, or everyone's when ``user_id`` is None."""
        with self._pool.connection() as conn:
            rows = conn.execute(
                SELECT_CONNECTIONS
                + """
                WHERE (%(user)s::bigint IS NULL OR c.user_id = %(user)s)
                  AND c.expires_at > now() AND c.user_version = u.token_version
                  AND EXISTS (SELECT 1 FROM oauth_tokens t
                              WHERE t.connection_id = c.id AND t.expires_at > now())
                ORDER BY c.created_at DESC, c.id DESC
                """,
                {"user": user_id},
            ).fetchall()
        return [AppConnection(**row) for row in rows]

    def connection(self, connection_id: int) -> AppConnection:
        with self._pool.connection() as conn:
            row = conn.execute(
                SELECT_CONNECTIONS + "WHERE c.id = %s", (connection_id,)
            ).fetchone()
        if row is None:
            raise NotFoundError(f"Connected app {connection_id} does not exist.")
        return AppConnection(**row)

    def disconnect(self, connection_id: int) -> None:
        with self._pool.connection() as conn:
            delete_connection(conn, connection_id)

    def disconnect_all(self) -> None:
        """Every app of everyone, and those someone is approving right now."""
        with self._pool.connection() as conn, conn.transaction():
            conn.execute("DELETE FROM oauth_connections")
            conn.execute("DELETE FROM oauth_codes")

    def touch(self, connection_id: int) -> None:
        """Note that an app was used; at most once a minute to spare writes."""
        with self._pool.connection() as conn:
            conn.execute(
                """
                UPDATE oauth_connections SET last_used_at = now()
                WHERE id = %s AND (
                    last_used_at IS NULL OR last_used_at < now() - interval '1 minute'
                )
                """,
                (connection_id,),
            )


def delete_connection(conn: psycopg.Connection, connection_id: int) -> None:
    conn.execute("DELETE FROM oauth_connections WHERE id = %s", (connection_id,))
